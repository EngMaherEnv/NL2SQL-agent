from typing import TypedDict, Annotated, List, Optional, Dict, Any
import operator

class AgentState(TypedDict):
    """
    Represents the state of the NL2SQL agent throughout the conversation.
    """
    session_id: str
    user_question: str
    original_question: Optional[str]  # Raw user input before rephrasing
    chat_history: List[Dict[str, str]]  # List of {"role": "user" | "assistant", "content": "..."}
    
    # Execution Tracking
    steps: List[str] # Log of steps taken (for UI)
    recursion_depth: int
    
    # SQL Generation
    generated_sql: Optional[str]
    sql_is_valid: bool
    validation_error: Optional[str]
    
    # Execution
    query_result: Optional[List[Dict[str, Any]]] # List of rows as dicts
    column_names: Optional[List[str]]
    execution_error: Optional[str]
    
    # Pagination
    total_rows: int
    total_pages: int
    page_size: int
    current_page: int
    
    # Query Planning
    query_complexity: Optional[str]                     # "SIMPLE" or "COMPLEX"
    query_plan: Optional[List[Dict[str, Any]]]          # List of plan steps
    current_plan_step: int                              # Index into query_plan (0-based)
    intermediate_results: Optional[List[Dict[str, Any]]] # Results from completed sub-steps

    # Debug / UI
    chat_history_used: Optional[str]  # The formatted chat history string sent to LLM

    # Final Response
    final_response: Optional[str]
    table_preview: Optional[List[Dict[str, Any]]] # First N rows for compact view
    suggested_questions: Optional[List[str]]  # Follow-up question suggestions
