from pydantic import BaseModel
from typing import List, Optional, Dict, Any

class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    page: int = 1
    page_size: int = 10

class StepDetail(BaseModel):
    step_number: int
    description: str
    sql: Optional[str] = None
    column_names: Optional[List[str]] = None
    rows: Optional[List[Dict[str, Any]]] = None
    row_count: int = 0

class ChatResponse(BaseModel):
    markdown_answer: str
    table_preview: Optional[List[Dict[str, Any]]] = None
    table_full: Optional[List[Dict[str, Any]]] = None
    total_rows: int = 0
    total_pages: int = 0
    current_page: int = 1
    session_id: str
    query_id: Optional[str] = None
    generated_sql: Optional[str] = None
    steps: List[str] = []
    step_details: Optional[List[StepDetail]] = None
    query_complexity: Optional[str] = None
    original_question: Optional[str] = None
    rephrased_question: Optional[str] = None
    chat_history_used: Optional[str] = None
    query_plan: Optional[List[Dict[str, Any]]] = None
    suggested_questions: Optional[List[str]] = None
