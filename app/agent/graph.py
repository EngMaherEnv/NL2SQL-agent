from langgraph.graph import StateGraph, END
from app.agent.state import AgentState
from app.agent.nodes import (
    input_guard,
    question_rephraser,
    query_planner,
    query_generator,
    query_validator,
    query_executer,
    step_aggregator,
    response_generator
)
from app.utils.logging_utils import logger

workflow = StateGraph(AgentState)

workflow.add_node("input_guard", input_guard)
workflow.add_node("question_rephraser", question_rephraser)
workflow.add_node("query_planner", query_planner)
workflow.add_node("query_generator", query_generator)
workflow.add_node("query_validator", query_validator)
workflow.add_node("query_executer", query_executer)
workflow.add_node("step_aggregator", step_aggregator)
workflow.add_node("response_generator", response_generator)

def guard_router(state: AgentState):
    if state.get("final_response"):
        logger.info("--- ROUTING: Input Guard -> END (blocked or error)")
        return END
    logger.info("--- ROUTING: Input Guard -> Question Rephraser")
    return "question_rephraser"

def validation_router(state: AgentState):
    if state.get("sql_is_valid"):
        logger.info("--- ROUTING: Query Validator -> Query Executer (SQL valid)")
        return "query_executer"
    # Schema errors (EXPLAIN failures) are retryable; security errors are not
    validation_error = state.get("validation_error", "")
    is_schema_error = "Schema error" in validation_error
    retries = state.get("recursion_depth", 0)
    if is_schema_error and retries < 3:
        logger.info(f"--- ROUTING: Query Validator -> Query Generator (RETRY schema error {retries}/3)")
        return "query_generator"
    logger.info("--- ROUTING: Query Validator -> Response Generator (SQL invalid)")
    return "response_generator"

def execution_router(state: AgentState):
    if state.get("execution_error") and state.get("recursion_depth", 0) < 3:
        logger.info(f"--- ROUTING: Query Executer -> Query Generator (RETRY {state.get('recursion_depth', 0)}/3)")
        return "query_generator"
    logger.info("--- ROUTING: Query Executer -> Step Aggregator")
    return "step_aggregator"

def step_router(state: AgentState):
    """Routes after step aggregation: more steps -> query_generator, done -> response_generator"""
    plan = state.get("query_plan")
    current_step = state.get("current_plan_step", 0)

    if plan and current_step < len(plan):
        logger.info(f"--- ROUTING: Step Aggregator -> Query Generator (step {current_step + 1}/{len(plan)})")
        return "query_generator"

    logger.info("--- ROUTING: Step Aggregator -> Response Generator (all steps complete)")
    return "response_generator"

workflow.set_entry_point("input_guard")

workflow.add_conditional_edges(
    "input_guard",
    guard_router,
    {
        END: END,
        "question_rephraser": "question_rephraser"
    }
)

workflow.add_edge("question_rephraser", "query_planner")

workflow.add_edge("query_planner", "query_generator")

workflow.add_edge("query_generator", "query_validator")

workflow.add_conditional_edges(
    "query_validator",
    validation_router,
    {
        "query_executer": "query_executer",
        "query_generator": "query_generator",
        "response_generator": "response_generator"
    }
)

workflow.add_conditional_edges(
    "query_executer",
    execution_router,
    {
        "query_generator": "query_generator",
        "step_aggregator": "step_aggregator"
    }
)

workflow.add_conditional_edges(
    "step_aggregator",
    step_router,
    {
        "query_generator": "query_generator",
        "response_generator": "response_generator"
    }
)

workflow.add_edge("response_generator", END)

app_graph = workflow.compile()
