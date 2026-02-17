from typing import Dict, Any, List, Optional
from langchain_core.messages import SystemMessage, HumanMessage, BaseMessage
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.database.database import get_db
from app.database.models import ChatSession, ChatMessage
from app.agent.state import AgentState
from app.agent.prompts import SQL_GENERATION_PROMPT, RESPONSE_GENERATION_PROMPT
from app.utils.security import validate_sql_query
from app.utils.logging_utils import logger
from app.utils.error_handler import AgentError, LLMContextError, DatabaseError, SecurityError
from app.database.schema_info import default_schema_info
import os
import json
import re
import time

def _create_llm():
    """Create the LLM instance based on LLM_PROVIDER env var."""
    provider = os.getenv("LLM_PROVIDER", "ollama").lower()

    if provider == "openai":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            api_key=os.getenv("OPENAI_API_KEY"),
            temperature=0,
        )
    elif provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5-20250929"),
            api_key=os.getenv("ANTHROPIC_API_KEY"),
            temperature=0,
            max_tokens=1024,
        )
    else:
        from langchain_ollama import ChatOllama
        return ChatOllama(
            model=os.getenv("MODEL_NAME", "deepseek-r1:8b"),
            base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
            temperature=0,
            timeout=60.0,
        )

llm = _create_llm()


def extract_json(raw_text: str) -> Optional[dict]:
    """
    Extracts a JSON object from LLM output, regardless of model.
    Handles reasoning tags, markdown wrappers, and extra text around JSON.
    """
    # First, strip <think>...</think> reasoning blocks (deepseek-r1)
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()

    # Try parsing the cleaned text directly
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Strip markdown code fences
    cleaned = re.sub(r"```(?:json)?", "", cleaned).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Find the first { ... } block
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    # If multiple JSON-like blocks exist, try each one
    for match in re.finditer(r"\{[^{}]*\}", cleaned):
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            continue

    return None


def trim_history(history: List[BaseMessage], max_messages: int = 10) -> List[BaseMessage]:
    """Keeps only the last N messages to prevent context overflow."""
    if len(history) > max_messages:
        return history[-max_messages:]
    return history

def get_chat_history(session_id: str, limit: int = 5) -> str:
    """Retrieves formatted chat history for the given session."""
    db = next(get_db())
    try:
        # Check if session exists
        session = db.query(ChatSession).filter(ChatSession.session_id == session_id).first()
        if not session:
            return "No previous history."

        # Get last N messages (each exchange can have up to 4 messages:
        # user + rephrased + assistant + query results, so fetch limit * 4)
        messages = db.query(ChatMessage)\
            .filter(ChatMessage.session_id == session_id)\
            .order_by(ChatMessage.created_at.desc())\
            .limit(limit * 4)\
            .all()

        if not messages:
            return "No previous history."

        # Sort back to chronological order
        messages.reverse()

        formatted_history = ""
        for msg in messages:
            formatted_history += f"{msg.role.capitalize()}: {msg.content}\n"

        return formatted_history
    except Exception as e:
        logger.error(f"Failed to retrieve chat history: {e}")
        return "Error retrieving history."
    finally:
        db.close()

def save_chat_exchange(session_id: str, user_msg: str, assistant_msg: str,
                       rephrased_msg: str = None, result_data: List[Dict[str, Any]] = None):
    """Saves the user question, optional rephrased version, query results, and assistant response to the database."""
    db = next(get_db())
    try:
        # Ensure session exists
        session = db.query(ChatSession).filter(ChatSession.session_id == session_id).first()
        if not session:
            session = ChatSession(session_id=session_id)
            db.add(session)
            db.commit()

        # Save User Message
        db.add(ChatMessage(session_id=session_id, role="user", content=user_msg))
        # Save Rephrased version (if different from original)
        if rephrased_msg and rephrased_msg != user_msg:
            db.add(ChatMessage(session_id=session_id, role="system", content=f"[Rephrased] {rephrased_msg}"))
        # Save Assistant Message
        db.add(ChatMessage(session_id=session_id, role="assistant", content=assistant_msg))
        # Save a compact snapshot of the query results so follow-up questions can reference the data
        if result_data:
            preview_rows = result_data[:5]  # First 5 rows is enough for context
            columns = list(preview_rows[0].keys()) if preview_rows else []
            compact = ", ".join(columns) + "\n"
            for row in preview_rows:
                compact += " | ".join(str(row.get(c, "")) for c in columns) + "\n"
            if len(result_data) > 5:
                compact += f"... and {len(result_data) - 5} more rows"
            db.add(ChatMessage(session_id=session_id, role="system", content=f"[Query Results]\n{compact}"))

        db.commit()
    except Exception as e:
        logger.error(f"Failed to save chat exchange: {e}")
        db.rollback()
    finally:
        db.close()

def input_guard(state: AgentState) -> Dict[str, Any]:
    """
    Checks the user input using LLM-based classification.
    """
    logger.info("=" * 60)
    logger.info(">>> INPUT GUARD: Started")
    start = time.time()

    question = state.get("user_question")
    logger.info(f"    Question: {question}")

    if not question or not question.strip():
        logger.info("<<< INPUT GUARD: Ended (empty question)")
        return {"final_response": "Please ask a question."}

    try:
        from app.agent.prompts import SECURITY_GUARD_PROMPT

        # Include chat history so the guard understands follow-up questions
        session_id = state.get("session_id")
        chat_history = get_chat_history(session_id) if session_id else "No previous history."

        logger.info("    Sending question to LLM for safety classification...")
        messages = [HumanMessage(content=SECURITY_GUARD_PROMPT.format(
            question=question,
            chat_history=chat_history
        ))]

        response = llm.invoke(messages)
        raw_content = response.content.strip()
        logger.info(f"    LLM Raw Response: {raw_content}")

        parsed = extract_json(raw_content)
        if parsed and "classification" in parsed:
            classification = parsed["classification"].upper()
            logger.info(f"    JSON parsed successfully: {parsed}")
        else:
            logger.warning(f"    Could not parse JSON, falling back to keyword search")
            classification = "UNSAFE" if "UNSAFE" in raw_content.upper() and "SAFE" not in raw_content.upper() else "SAFE"

        logger.info(f"    Classification Result: {classification}")

        if "UNSAFE" in classification:
            logger.warning(f"    BLOCKED: Input classified as UNSAFE")
            logger.info(f"<<< INPUT GUARD: Ended ({time.time() - start:.2f}s) - BLOCKED")
            return {"final_response": "I cannot execute that command. My security guard classified it as unsafe."}

    except Exception as e:
        logger.error(f"    Input Guard failed: {e}")
        logger.info(f"<<< INPUT GUARD: Ended ({time.time() - start:.2f}s) - ERROR")
        raise AgentError(f"Security check failed: {e}", "I'm having trouble checking security protocols right now.")

    logger.info(f"<<< INPUT GUARD: Ended ({time.time() - start:.2f}s) - SAFE")
    return {"steps": state.get("steps", []) + ["Input Guard: Input is SAFE"]}

def _needs_rephrasing(question: str) -> bool:
    """
    Code-level check: does this question contain pronouns or vague references
    that need resolving from chat history?  If not, skip the LLM call entirely.
    """
    q_lower = question.lower()

    # Personal / object pronouns that refer to a previous entity
    pronoun_patterns = [
        r'\b(he|him|his|she|her|hers|they|them|their|theirs)\b',
        r'\b(it|its)\b(?!\s+(is|was|has|does|should|would|could|can|will|seems|appears))',  # "it" as pronoun but not "it is..."
    ]

    # Demonstrative + domain noun — "that car", "this customer", "those rentals"
    demonstrative_patterns = [
        r'\b(that|this|those|these)\s+(one|customer|car|branch|rental|payment|vehicle|person|guy|man|woman)',
        r'\b(the same|same)\s+(customer|car|branch|rental|payment|vehicle)',
    ]

    # Vague references that need context — "the previous", "more details", "what about"
    vague_patterns = [
        r'\b(previous|above|last|first)\s+(one|customer|car|result)',
        r'\bwhat about\b',
        r'\bshow more\b',
        r'\bmore details\b',
        r'\band\s+(how|what|where|when|why)\b',  # "and how much..." continuation
    ]

    # Implicit follow-ups — short questions that clearly depend on previous context
    followup_patterns = [
        r'^for\s+wh',                   # "for which cars", "for what", "for whom"
        r'^(which|what|where|who|how)\b(?!.*\b(cars?|customers?|branches?|rentals?|payments?)\s+(is|are|was|were|do|does|did|has|have|had)\b)',
        # ^ "which cars" alone is a follow-up, but "which cars are available" is self-contained
        r'^(and|but|also|or)\s',         # "and how much", "but who", "also show"
        r'^(about|regarding)\s',         # "about the payments"
        r'^how\s+(much|many|long)\b',    # "how much did he pay" (short follow-up)
    ]

    # Short questions (<=5 words) without a clear subject are likely follow-ups
    word_count = len(q_lower.split())
    if word_count <= 4:
        # Very short, check if it has a clear standalone subject
        has_subject = bool(re.search(
            r'\b(show|list|find|get|display|count)\s+(all|me|every)?\s*(cars?|customers?|branches?|rentals?|payments?|maintenance)',
            q_lower
        ))
        if not has_subject:
            return True

    all_patterns = pronoun_patterns + demonstrative_patterns + vague_patterns + followup_patterns
    for pattern in all_patterns:
        if re.search(pattern, q_lower):
            return True

    return False


def question_rephraser(state: AgentState) -> Dict[str, Any]:
    """
    Rephrases the user's raw question into a clear, self-contained statement
    by resolving pronouns, references, and context from chat history.
    Only calls the LLM when the question actually contains pronouns or vague references.
    """
    logger.info("=" * 60)
    logger.info(">>> QUESTION REPHRASER: Started")
    start = time.time()

    question = state["user_question"]
    session_id = state.get("session_id")
    steps = state.get("steps", [])

    chat_history = get_chat_history(session_id) if session_id else "No previous history."

    # If no chat history, skip rephrasing — the question is already self-contained
    if chat_history == "No previous history." or chat_history == "Error retrieving history.":
        logger.info("    No chat history, skipping rephrase")
        logger.info(f"<<< QUESTION REPHRASER: Ended ({time.time() - start:.2f}s) - SKIPPED")
        return {
            "original_question": question,
            "chat_history_used": chat_history,
            "steps": steps + ["Question Rephraser: No history, question unchanged."]
        }

    # Code-level check: does the question actually need rephrasing?
    if not _needs_rephrasing(question):
        logger.info(f"    Question is already clear (no pronouns/references), skipping rephrase")
        logger.info(f"<<< QUESTION REPHRASER: Ended ({time.time() - start:.2f}s) - SKIPPED (clear question)")
        return {
            "original_question": question,
            "chat_history_used": chat_history,
            "steps": steps + ["Question Rephraser: Question is clear, no rephrasing needed."]
        }

    from app.agent.prompts import REPHRASE_QUESTION_PROMPT
    formatted_prompt = REPHRASE_QUESTION_PROMPT.format(
        question=question,
        chat_history=chat_history
    )

    messages = [HumanMessage(content=formatted_prompt)]

    logger.info("    Sending question to LLM for rephrasing...")
    try:
        response = llm.invoke(messages)
    except Exception as e:
        logger.error(f"    LLM invocation failed: {e}")
        logger.info(f"<<< QUESTION REPHRASER: Ended ({time.time() - start:.2f}s) - LLM ERROR, keeping original")
        return {
            "original_question": question,
            "chat_history_used": chat_history,
            "steps": steps + ["Question Rephraser: LLM error, keeping original question."]
        }

    raw_content = response.content.strip()
    logger.info(f"    LLM Raw Response: {raw_content}")

    parsed = extract_json(raw_content)
    if parsed and "rephrased" in parsed:
        rephrased = parsed["rephrased"].strip()
        logger.info(f"    Original:  {question}")
        logger.info(f"    Rephrased: {rephrased}")
        logger.info(f"<<< QUESTION REPHRASER: Ended ({time.time() - start:.2f}s) - REPHRASED")
        return {
            "original_question": question,
            "user_question": rephrased,
            "chat_history_used": chat_history,
            "steps": steps + [f"Question Rephraser: \"{question}\" → \"{rephrased}\""]
        }
    else:
        logger.warning(f"    Could not parse rephrase response, keeping original")
        logger.info(f"<<< QUESTION REPHRASER: Ended ({time.time() - start:.2f}s) - PARSE FAILED, keeping original")
        return {
            "original_question": question,
            "chat_history_used": chat_history,
            "steps": steps + ["Question Rephraser: Parse failed, keeping original question."]
        }

def query_planner(state: AgentState) -> Dict[str, Any]:
    """
    Analyzes question complexity and creates a query plan.
    SIMPLE questions get a 1-step plan; COMPLEX questions get 2-4 steps.
    """
    logger.info("=" * 60)
    logger.info(">>> QUERY PLANNER: Started")
    start = time.time()

    question = state["user_question"]
    session_id = state.get("session_id")
    steps = state.get("steps", [])

    chat_history = get_chat_history(session_id)
    schema_context = default_schema_info.get_schema()

    from app.agent.prompts import QUERY_PLANNER_PROMPT
    formatted_prompt = QUERY_PLANNER_PROMPT.format(
        schema_context=schema_context,
        question=question,
        chat_history=chat_history
    )

    messages = [HumanMessage(content=formatted_prompt)]

    logger.info("    Sending question to LLM for complexity analysis...")
    try:
        response = llm.invoke(messages)
    except Exception as e:
        logger.error(f"    LLM invocation failed: {e}")
        logger.info(f"<<< QUERY PLANNER: Ended ({time.time() - start:.2f}s) - LLM ERROR, defaulting to SIMPLE")
        return {
            "query_complexity": "SIMPLE",
            "query_plan": None,
            "current_plan_step": 0,
            "intermediate_results": [],
            "steps": steps + ["Query Planner: LLM error, defaulting to SIMPLE path"]
        }

    raw_content = response.content.strip()
    logger.info(f"    LLM Raw Response:\n{raw_content}")

    parsed = extract_json(raw_content)

    if parsed and "complexity" in parsed and "plan" in parsed:
        complexity = parsed["complexity"].upper()
        plan = parsed["plan"]
        logger.info(f"    Complexity: {complexity}, Plan steps: {len(plan)}")

        if not isinstance(plan, list) or len(plan) == 0:
            logger.warning("    Invalid plan structure, defaulting to SIMPLE")
            complexity = "SIMPLE"
            plan = None

        if plan and len(plan) > 4:
            logger.warning(f"    Plan has {len(plan)} steps, capping at 4")
            plan = plan[:4]
    else:
        logger.warning("    Could not parse planner response, defaulting to SIMPLE")
        complexity = "SIMPLE"
        plan = None

    logger.info(f"<<< QUERY PLANNER: Ended ({time.time() - start:.2f}s) - {complexity}")
    return {
        "query_complexity": complexity,
        "query_plan": plan,
        "current_plan_step": 0,
        "intermediate_results": [],
        "steps": steps + [f"Query Planner: Classified as {complexity}" +
                         (f" with {len(plan)} steps" if plan else "")]
    }

def query_generator(state: AgentState) -> Dict[str, Any]:
    """
    Generates a SQL query from the natural language question.
    Plan-aware: uses PLAN_AWARE_SQL_GENERATION_PROMPT when a multi-step plan exists.
    """
    logger.info("=" * 60)
    logger.info(">>> QUERY GENERATOR: Started")
    start = time.time()

    question = state["user_question"]
    session_id = state.get("session_id")
    steps = state.get("steps", [])
    plan = state.get("query_plan")
    current_step_index = state.get("current_plan_step", 0)
    # Only use plan-aware prompt for actual multi-step queries (2+ steps).
    # For 1-step plans, use the simpler SQL_GENERATION_PROMPT — context
    # resolution is now handled by the question_rephraser node upstream.
    is_multi_step = plan is not None and len(plan) > 1

    # Handle Recursion / Error Correction
    execution_error = state.get("execution_error")
    is_retry = execution_error is not None and execution_error != ""
    if is_retry:
        logger.info(f"    Retry mode - previous error: {execution_error}")

    # Retrieve History & Schema
    logger.info("    Retrieving chat history...")
    chat_history = get_chat_history(session_id)
    logger.info("    Loading database schema...")
    schema_context = default_schema_info.get_schema()

    # Add error context for retry — with targeted guidance for column errors
    if execution_error:
        error_hint = f"\nSystem: Previous query failed with error: {execution_error}."
        if "does not exist" in execution_error.lower():
            error_hint += (
                "\nCRITICAL: You referenced a column that does NOT exist on that table. "
                "Check the schema above VERY carefully. Key relationships: "
                "payments links to rentals (via rental_id), NOT directly to customers. "
                "rentals links to customers (via customer_id) and cars (via car_id). "
                "To find payments for a customer, JOIN payments → rentals → customers."
            )
        error_hint += " Please generate a corrected query."
        chat_history += error_hint
        steps.append(f"Query Generator: Retrying... (Error: {execution_error})")

    # --- Plan-aware vs Simple prompt selection ---
    if is_multi_step:
        current_plan = plan[current_step_index]
        step_number = current_plan.get("step_number", current_step_index + 1)
        step_description = current_plan.get("description", "")
        sql_hint = current_plan.get("sql_hint", "")
        total_steps = len(plan)

        # For 1-step plans, neutralize the sql_hint to prevent the model
        # from copying a potentially wrong hint literally.  The description
        # already carries the planner's contextual understanding (e.g.
        # resolved pronouns), which is all we need.
        if total_steps == 1:
            sql_hint = "Follow the schema relationships to determine correct joins. Do NOT assume columns exist — check the schema."

        # Format previous step results — emphasize concrete values for the LLM
        intermediate = state.get("intermediate_results", [])
        depends_on = current_plan.get("depends_on", [])
        if intermediate:
            prev_results_text = ""
            concrete_values_summary = ""
            for result in intermediate:
                display_rows = result['rows'][:10]
                prev_results_text += f"\nStep {result['step_number']}: {result['description']}\n"
                prev_results_text += f"Columns: {result['column_names']}\n"
                prev_results_text += f"Data: {json.dumps(display_rows, default=str)}\n"
                # Extract key values to make them very explicit
                if display_rows:
                    for col in result['column_names']:
                        values = [row[col] for row in display_rows if col in row]
                        if values and len(values) <= 5:
                            prev_results_text += f"  -> {col} values: {values}\n"
                            concrete_values_summary += f"{col} = {values[0] if len(values) == 1 else values}, "

            # For dependent steps, ALWAYS replace the planner's sql_hint
            # The small model copies sql_hint literally (including <step_1_xxx> placeholders)
            if depends_on:
                if concrete_values_summary:
                    sql_hint = f"Use concrete values from previous steps: {concrete_values_summary.rstrip(', ')}. Query only real tables from the schema."
                    logger.info(f"    Replaced sql_hint with concrete values for dependent step")
                else:
                    sql_hint = "Previous steps returned no data. Write the query using the original question context and schema. Do NOT use any placeholder like <step_1_...>."
                    logger.info(f"    Replaced sql_hint (no previous data available)")

        else:
            prev_results_text = "None (this is the first step)"

        # Safety net: strip any <placeholder> patterns the planner may have left
        sql_hint = re.sub(r'<step_\d+_\w+>', '', sql_hint).strip()

        logger.info(f"    Plan-aware mode: step {step_number}/{total_steps}")
        logger.info(f"    Step description: {step_description}")
        logger.info(f"    sql_hint being sent: {sql_hint}")

        from app.agent.prompts import PLAN_AWARE_SQL_GENERATION_PROMPT
        formatted_prompt = PLAN_AWARE_SQL_GENERATION_PROMPT.format(
            schema_context=schema_context,
            question=question,
            step_number=step_number,
            total_steps=total_steps,
            step_description=step_description,
            sql_hint=sql_hint,
            previous_results=prev_results_text,
            chat_history=chat_history
        )

        messages = [
            SystemMessage(content=formatted_prompt),
            HumanMessage(content=f"Generate SQL for step {step_number}: {step_description}")
        ]
        steps.append(f"Query Generator: Working on plan step {step_number}/{total_steps}...")
    else:
        # --- SIMPLE path (unchanged) ---
        formatted_system_prompt = SQL_GENERATION_PROMPT.format(
            chat_history=chat_history,
            question=question,
            schema_context=schema_context
        )

        messages = [
            SystemMessage(content=formatted_system_prompt),
            HumanMessage(content=question)
        ]
        steps.append(f"Query Generator: analyzing schema and question...")

    # --- LLM call and JSON parsing (shared) ---
    logger.info("    Sending prompt to LLM for SQL generation...")
    try:
        response = llm.invoke(messages)
    except Exception as e:
        logger.error(f"    LLM invocation failed: {e}")
        logger.info(f"<<< QUERY GENERATOR: Ended ({time.time() - start:.2f}s) - LLM ERROR")
        return {
            "generated_sql": None,
            "validation_error": f"LLM Error: {str(e)}",
            "steps": steps + [f"Query Generator: Failed with LLM error: {e}"]
        }

    raw_content = response.content
    logger.info(f"    LLM Raw Response:\n{raw_content}")

    # Parse structured JSON response
    logger.info("    Parsing JSON from LLM response...")
    parsed = extract_json(raw_content)
    if parsed and "sql" in parsed:
        generated_sql = parsed["sql"].strip()
        logger.info(f"    JSON parsed successfully")
    else:
        # Fallback: try to find a SELECT statement in the raw output
        logger.warning("    JSON parsing failed, attempting fallback extraction")
        cleaned = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL).strip()
        select_match = re.search(r"(SELECT\s+.+?)(?:;|\s*[}\]`]|\Z)", cleaned, re.DOTALL | re.IGNORECASE)
        generated_sql = select_match.group(1).strip() if select_match else None

    # Clean any leftover <think> tags, markdown, or trailing artifacts from the SQL
    if generated_sql:
        generated_sql = re.sub(r"<think>.*?</think>", "", generated_sql, flags=re.DOTALL).strip()
        generated_sql = re.sub(r'```.*$', '', generated_sql, flags=re.DOTALL).strip()
        generated_sql = re.sub(r'[\s}`]+$', '', generated_sql).strip()

    logger.info(f"    Extracted SQL: {generated_sql}")

    if not generated_sql:
        logger.info(f"<<< QUERY GENERATOR: Ended ({time.time() - start:.2f}s) - FAILED to extract SQL")
        return {
            "generated_sql": None,
            "sql_is_valid": False,
            "validation_error": "Could not extract SQL from response.",
            "steps": steps + ["Query Generator: Failed to extract SQL."]
        }

    step_label = f" for step {plan[current_step_index].get('step_number', current_step_index + 1)}" if is_multi_step else ""
    logger.info(f"<<< QUERY GENERATOR: Ended ({time.time() - start:.2f}s) - SQL Generated{step_label}")
    return {
        "generated_sql": generated_sql,
        "steps": steps + [f"Query Generator: Generated SQL{step_label}."],
        "recursion_depth": state.get("recursion_depth", 0) + 1,
        "execution_error": None
    }

def query_validator(state: AgentState) -> Dict[str, Any]:
    """
    Validates the generated SQL query using security rules.
    """
    logger.info("=" * 60)
    logger.info(">>> QUERY VALIDATOR: Started")
    start = time.time()

    sql = state.get("generated_sql")
    if not sql:
        logger.info("<<< QUERY VALIDATOR: Ended - No SQL to validate")
        return {"sql_is_valid": False}

    logger.info(f"    Validating SQL: {sql}")

    try:
        is_valid, error = validate_sql_query(sql)

        if is_valid:
            logger.info("    Validation Result: PASSED")
            logger.info(f"<<< QUERY VALIDATOR: Ended ({time.time() - start:.2f}s) - PASSED")
            return {
                "sql_is_valid": True,
                "validation_error": None,
                "steps": state.get("steps", []) + ["Query Validator: SQL is valid and safe."]
            }
        else:
            logger.warning(f"    Validation Result: FAILED - {error}")
            logger.info(f"<<< QUERY VALIDATOR: Ended ({time.time() - start:.2f}s) - FAILED")
            result = {
                "sql_is_valid": False,
                "validation_error": error,
                "steps": state.get("steps", []) + [f"Query Validator: SQL invalid: {error}"]
            }
            # For schema errors (EXPLAIN failures), set execution_error and
            # bump recursion_depth so the generator treats it as a retry.
            if "Schema error" in error:
                result["execution_error"] = error
                result["recursion_depth"] = state.get("recursion_depth", 0) + 1
            return result
    except Exception as e:
        logger.error(f"    Validator logic error: {e}")
        logger.info(f"<<< QUERY VALIDATOR: Ended ({time.time() - start:.2f}s) - ERROR")
        return {
            "sql_is_valid": False,
            "validation_error": f"Validation system error: {e}",
            "steps": state.get("steps", []) + [f"Query Validator: System error: {e}"]
        }

def query_executer(state: AgentState) -> Dict[str, Any]:
    """
    Executes the validated SQL query against the database with strict pagination.
    """
    logger.info("=" * 60)
    logger.info(">>> QUERY EXECUTER: Started")
    start = time.time()

    sql = state.get("generated_sql")
    if not state.get("sql_is_valid") or not sql:
        logger.info("<<< QUERY EXECUTER: Ended - Skipped (invalid or no SQL)")
        return {}

    # Determine if this is an intermediate step (needs full data, not paginated)
    plan = state.get("query_plan")
    current_step_index = state.get("current_plan_step", 0)
    is_intermediate_step = plan and len(plan) > 1 and current_step_index < len(plan) - 1

    # Remove any existing semicolon
    sql = sql.strip().rstrip(';').strip()

    if is_intermediate_step:
        # Intermediate steps: keep LLM's LIMIT (e.g. "top 1 branch") but remove OFFSET
        sql = re.sub(r'\bOFFSET\s+\d+\b', '', sql, flags=re.IGNORECASE).strip()
    else:
        # Final step / simple query: strip LLM's LIMIT/OFFSET, we apply our own pagination
        sql = re.sub(r'\bLIMIT\s+\d+\b', '', sql, flags=re.IGNORECASE)
        sql = re.sub(r'\bOFFSET\s+\d+\b', '', sql, flags=re.IGNORECASE)
        sql = sql.strip()

    # Check if the SQL already has a LIMIT (from the LLM, kept for intermediate steps)
    has_limit = bool(re.search(r'\bLIMIT\s+\d+\b', sql, flags=re.IGNORECASE))

    if is_intermediate_step:
        # Intermediate steps: use LLM's own LIMIT if present, otherwise cap at 500
        page = 1
        page_size = 500
        offset = 0
        logger.info(f"    Intermediate step {current_step_index + 1}/{len(plan)} - {'using LLM LIMIT' if has_limit else 'fetching up to 500 rows'}")
    else:
        # Final step or simple query: use user pagination
        page = state.get("current_page", 1)
        page_size = state.get("page_size", 10)
        offset = (page - 1) * page_size

    logger.info(f"    Executing SQL (cleaned): {sql}")
    logger.info(f"    Pagination: page={page}, page_size={page_size}, offset={offset}")

    db = next(get_db())
    try:
        # 1. Get Total Rows (Efficiently)
        logger.info("    Counting total rows...")
        count_sql = f"SELECT COUNT(*) FROM ({sql}) AS total_query"
        total_rows = db.execute(text(count_sql)).scalar()
        logger.info(f"    Total rows found: {total_rows}")

        # 2. Apply Pagination (skip if intermediate step already has LIMIT)
        if is_intermediate_step and has_limit:
            paged_sql = sql  # Use as-is, LLM's LIMIT is intentional
        else:
            paged_sql = f"{sql} LIMIT {page_size} OFFSET {offset}"
        logger.info(f"    Executing paginated query...")

        # Execute paged query
        result = db.execute(text(paged_sql))

        # Get column names
        column_names = list(result.keys())
        rows = [dict(zip(column_names, row)) for row in result.fetchall()]

        # Calculate total pages
        import math
        if is_intermediate_step:
            total_pages = 1
        else:
            total_pages = math.ceil(total_rows / page_size) if total_rows > 0 else 0

        logger.info(f"    Results: {len(rows)} rows returned (page {page}/{total_pages})")
        logger.info(f"    Columns: {column_names}")
        logger.info(f"<<< QUERY EXECUTER: Ended ({time.time() - start:.2f}s) - SUCCESS")

        return {
            "query_result": rows,
            "column_names": column_names,
            "total_rows": total_rows,
            "total_pages": total_pages,
            "current_page": page,
            "execution_error": None,
            "steps": state.get("steps", []) + [f"Query Executer: Executed successfully. Found {total_rows} rows."]
        }

    except SQLAlchemyError as e:
        logger.error(f"    Database error: {str(e)}", exc_info=True)
        # Include the actual DB error so the retry mechanism can inform the LLM
        actual_error = str(e).split('\n')[0]  # First line of the error (most relevant)
        logger.info(f"<<< QUERY EXECUTER: Ended ({time.time() - start:.2f}s) - DB ERROR")
        return {
            "query_result": None,
            "execution_error": f"Database error: {actual_error}",
            "steps": state.get("steps", []) + [f"Query Executer: Database error: {actual_error}"]
        }
    except Exception as e:
        logger.error(f"    Unexpected error: {e}", exc_info=True)
        logger.info(f"<<< QUERY EXECUTER: Ended ({time.time() - start:.2f}s) - UNEXPECTED ERROR")
        raise AgentError(f"Execution failed: {e}", "An unexpected error occurred while querying the database.")
    finally:
        db.close()

def step_aggregator(state: AgentState) -> Dict[str, Any]:
    """
    Aggregates results from the current execution step.
    For multi-step plans, saves intermediate results and prepares for next step.
    For simple queries, passes through unchanged.
    """
    logger.info("=" * 60)
    logger.info(">>> STEP AGGREGATOR: Started")
    start = time.time()

    plan = state.get("query_plan")
    current_step_index = state.get("current_plan_step", 0)
    steps = state.get("steps", [])

    # If no plan at all, pass through
    if not plan:
        logger.info(f"<<< STEP AGGREGATOR: Ended ({time.time() - start:.2f}s) - Simple query, passing through")
        return {"steps": steps + ["Step Aggregator: Simple query, no aggregation needed."]}

    # For single-step plans, pass through but mark step as complete to prevent infinite loop
    if len(plan) <= 1:
        logger.info(f"<<< STEP AGGREGATOR: Ended ({time.time() - start:.2f}s) - Single-step plan, marking complete")
        return {
            "current_plan_step": len(plan),
            "steps": steps + ["Step Aggregator: Single-step plan complete."]
        }

    # Check if the current step failed (exhausted retries)
    execution_error = state.get("execution_error")
    if execution_error:
        logger.warning(f"    Step {current_step_index + 1}/{len(plan)} FAILED after retries: {execution_error}")
        logger.info(f"<<< STEP AGGREGATOR: Ended ({time.time() - start:.2f}s) - Step failed, aborting plan")
        # Force plan to end — set current_plan_step beyond plan length so step_router goes to response_generator
        return {
            "current_plan_step": len(plan),
            "execution_error": execution_error,
            "steps": steps + [f"Step Aggregator: Step {current_step_index + 1} failed. Aborting multi-step plan."]
        }

    # Multi-step: save current results as intermediate
    intermediate = list(state.get("intermediate_results", []))
    current_plan = plan[current_step_index]

    result_entry = {
        "step_number": current_plan.get("step_number", current_step_index + 1),
        "description": current_plan.get("description", f"Step {current_step_index + 1}"),
        "column_names": state.get("column_names", []),
        "rows": state.get("query_result", []) or [],
        "sql": state.get("generated_sql", "")
    }

    intermediate.append(result_entry)
    next_step_index = current_step_index + 1

    logger.info(f"    Saved results for step {current_step_index + 1}/{len(plan)}")
    logger.info(f"    Next step index: {next_step_index}, Total steps: {len(plan)}")

    more_steps = next_step_index < len(plan)
    logger.info(f"<<< STEP AGGREGATOR: Ended ({time.time() - start:.2f}s) - {'More steps' if more_steps else 'All complete'}")

    return {
        "intermediate_results": intermediate,
        "current_plan_step": next_step_index,
        # Reset per-step execution state for next iteration
        "generated_sql": None,
        "sql_is_valid": False,
        "validation_error": None,
        "query_result": None,
        "column_names": None,
        "execution_error": None,
        "recursion_depth": 0,
        "steps": steps + [f"Step Aggregator: Completed step {current_step_index + 1}/{len(plan)}. "
                         f"{'Moving to next step.' if more_steps else 'All steps complete.'}"]
    }

def response_generator(state: AgentState) -> Dict[str, Any]:
    """
    Generates the final natural language response based on query results.
    """
    logger.info("=" * 60)
    logger.info(">>> RESPONSE GENERATOR: Started")
    start = time.time()

    session_id = state.get("session_id")
    final_response = ""
    rows = []

    if state.get("validation_error"):
        logger.info(f"    Handling validation error: {state['validation_error']}")
        final_response = f"I cannot answer that. {state['validation_error']}"

    elif state.get("execution_error"):
        logger.info(f"    Handling execution error: {state['execution_error']}")
        final_response = f"I encountered an error executing the query. {state['execution_error']}"

    elif not state.get("generated_sql") and not state.get("intermediate_results"):
        logger.info("    No SQL was generated")
        final_response = "I failed to generate a valid query for your request."

    else:
        intermediate = state.get("intermediate_results", [])
        plan = state.get("query_plan")
        is_multi_step = intermediate and plan and len(plan) > 1

        if is_multi_step:
            # --- MULTI-STEP: combine all intermediate results ---
            logger.info(f"    Multi-step response: {len(intermediate)} steps completed")

            combined_results_text = ""
            all_rows = []
            for result in intermediate:
                combined_results_text += f"\n--- Step {result['step_number']}: {result['description']} ---\n"
                combined_results_text += f"SQL: {result['sql']}\n"
                combined_results_text += f"Columns: {result['column_names']}\n"
                combined_results_text += f"Data: {json.dumps(result['rows'][:20], default=str)}\n"
                all_rows.extend(result['rows'])

            rows = intermediate[-1]["rows"] if intermediate else []
            total_rows = len(all_rows)

            from app.agent.prompts import MULTI_STEP_RESPONSE_PROMPT
            prompt = MULTI_STEP_RESPONSE_PROMPT.format(
                question=state["user_question"],
                step_results=combined_results_text,
                total_steps=len(intermediate)
            )
        else:
            # --- SIMPLE: single query results ---
            rows = state.get("query_result", [])
            total_rows = state.get("total_rows", 0)

            logger.info(f"    Summarizing {total_rows} rows of results...")

            prompt = RESPONSE_GENERATION_PROMPT.format(
                question=state["user_question"],
                query=state["generated_sql"],
                results=json.dumps(rows, default=str),
                total_rows=total_rows
            )

        current_page = state.get("current_page", 1)
        total_pages = state.get("total_pages", 0)

        try:
            logger.info("    Sending results to LLM for natural language summary...")
            messages = [HumanMessage(content=prompt)]
            response_llm = llm.invoke(messages)
            raw_response = response_llm.content.strip()
            logger.info(f"    LLM Raw Response:\n{raw_response}")

            # Parse structured JSON response
            logger.info("    Parsing JSON from LLM response...")
            parsed = extract_json(raw_response)
            if parsed and "response" in parsed:
                final_response = parsed["response"]
                logger.info("    JSON parsed successfully")
            else:
                # Fallback: use the raw text after stripping any tags
                logger.warning("    JSON parsing failed, using cleaned raw text")
                final_response = re.sub(r"<think>.*?</think>", "", raw_response, flags=re.DOTALL).strip()

        except Exception as e:
            logger.error(f"    LLM Error: {e}")
            final_response = f"I found {total_rows} matching records, but I was unable to generate a summary due to an error. Please check the table view."
            steps = state.get("steps", [])
            logger.info(f"<<< RESPONSE GENERATOR: Ended ({time.time() - start:.2f}s) - LLM ERROR")
            return {
                 "final_response": final_response,
                 "table_preview": rows,
                 "table_full": rows,
                 "total_rows": total_rows,
                 "total_pages": total_pages,
                 "current_page": current_page,
                 "steps": steps + [f"Response Generator: LLM Failed: {e}"]
            }

        # Append Pagination Note if needed (only for simple queries with pagination)
        if not is_multi_step and total_pages > 1:
            final_response += f"\n\n(Showing page {current_page} of {total_pages}. Use 'Next' to see more.)"

    logger.info(f"    Final Response Preview: {final_response[:150]}...")

    # Save Exchange to Memory
    if session_id:
        try:
            logger.info("    Saving chat exchange to database...")
            # Save the original question (what user actually typed), not the rephrased version
            original_q = state.get("original_question") or state["user_question"]
            rephrased_q = state["user_question"] if state.get("original_question") else None
            save_chat_exchange(session_id, original_q, final_response,
                               rephrased_msg=rephrased_q, result_data=rows)
            logger.info("    Chat exchange saved")
        except Exception as e:
            logger.error(f"    Failed to save chat: {e}")

    # Generate follow-up question suggestions
    suggested_questions = []
    if rows and final_response and not final_response.startswith("I cannot"):
        try:
            from app.agent.prompts import SUGGEST_QUESTIONS_PROMPT
            results_summary = json.dumps(rows[:5], default=str) if rows else "No results"
            suggest_prompt = SUGGEST_QUESTIONS_PROMPT.format(
                question=state["user_question"],
                query=state.get("generated_sql", "N/A"),
                results_summary=results_summary,
                total_rows=state.get("total_rows", 0)
            )
            suggest_response = llm.invoke([HumanMessage(content=suggest_prompt)])
            suggest_parsed = extract_json(suggest_response.content.strip())
            if suggest_parsed and "suggestions" in suggest_parsed:
                suggested_questions = suggest_parsed["suggestions"][:3]
                logger.info(f"    Suggested questions: {suggested_questions}")
        except Exception as e:
            logger.warning(f"    Failed to generate suggestions: {e}")

    logger.info(f"<<< RESPONSE GENERATOR: Ended ({time.time() - start:.2f}s) - DONE")
    return {
        "final_response": final_response,
        "table_preview": rows, # Paged rows
        "table_full": rows,     # Currently page only
        "total_rows": state.get("total_rows", 0),
        "total_pages": state.get("total_pages", 0),
        "current_page": state.get("current_page", 1),
        "suggested_questions": suggested_questions,
        "steps": state.get("steps", []) + ["Response Generator: Formulated final answer."]
    }
