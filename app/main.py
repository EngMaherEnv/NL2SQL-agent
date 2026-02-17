from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from app.schemas import ChatRequest, ChatResponse
from app.agent.graph import app_graph
from app.database.seed_data import init_db
from app.utils.logging_utils import logger
import uuid
import os

from app.utils.error_handler import global_exception_handler
import time

# Columns that must NEVER be sent to the frontend, even if the LLM includes them via SELECT *
PRIVATE_COLUMNS = {
    "email", "phone", "driver_license", "national_id",
    "card_number", "card_expiry",
}


def filter_private_columns(rows):
    """Strip private columns from a list of row dicts before sending to the frontend."""
    if not rows:
        return rows
    return [{k: v for k, v in row.items() if k not in PRIVATE_COLUMNS} for row in rows]


def filter_private_column_names(column_names):
    """Strip private column names from a list."""
    if not column_names:
        return column_names
    return [c for c in column_names if c not in PRIVATE_COLUMNS]

app = FastAPI(title="NL2SQL Car Rental Agent")

app.add_exception_handler(Exception, global_exception_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def startup_event():
    try:
        init_db()
        logger.info("Database initialized/verified on startup.")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")

@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(request: ChatRequest):
    session_id = request.session_id or str(uuid.uuid4())

    logger.info("=" * 60)
    logger.info(">>> NEW REQUEST RECEIVED")
    logger.info(f"    Session ID: {session_id}")
    logger.info(f"    Message: {request.message}")
    logger.info(f"    Page: {request.page or 1}, Page Size: {request.page_size or 10}")
    logger.info("=" * 60)

    request_start = time.time()

    initial_state = {
        "user_question": request.message,
        "original_question": None,
        "session_id": session_id,
        "chat_history": [],
        "page_size": request.page_size or 10,
        "current_page": request.page or 1,
        "final_response": None,
        "generated_sql": None,
        "sql_is_valid": False,
        "query_result": None,
        "execution_error": None,
        "validation_error": None,
        "total_rows": 0,
        "table_preview": None,
        "recursion_depth": 0,
        "query_complexity": None,
        "query_plan": None,
        "current_plan_step": 0,
        "intermediate_results": [],
        "chat_history_used": None,
        "suggested_questions": [],
        "steps": []
    }

    final_state = app_graph.invoke(initial_state, {"recursion_limit": 50})

    total_time = time.time() - request_start
    logger.info("=" * 60)
    logger.info(f">>> REQUEST COMPLETED in {total_time:.2f}s")
    logger.info(f"    SQL: {final_state.get('generated_sql', 'N/A')}")
    logger.info(f"    Rows: {final_state.get('total_rows', 0)}")
    logger.info(f"    Steps: {final_state.get('steps', [])}")
    logger.info("=" * 60)

    # Build step details for the frontend (with private columns stripped)
    intermediate = final_state.get("intermediate_results", [])
    step_details = None
    if intermediate:
        from app.schemas import StepDetail
        step_details = [
            StepDetail(
                step_number=r.get("step_number", i + 1),
                description=r.get("description", f"Step {i + 1}"),
                sql=r.get("sql"),
                column_names=filter_private_column_names(r.get("column_names")),
                rows=filter_private_columns(r.get("rows", [])[:20]),
                row_count=len(r.get("rows", []))
            )
            for i, r in enumerate(intermediate)
        ]

    # Filter private columns from all table data sent to frontend
    response = ChatResponse(
        markdown_answer=final_state.get("final_response", "No response generated."),
        table_preview=filter_private_columns(final_state.get("table_preview")),
        table_full=filter_private_columns(final_state.get("query_result")),
        total_rows=final_state.get("total_rows", 0),
        query_id=final_state.get("generated_sql"),
        generated_sql=final_state.get("generated_sql"),
        total_pages=final_state.get("total_pages", 0),
        current_page=final_state.get("current_page", 1),
        session_id=session_id,
        steps=final_state.get("steps", []),
        step_details=step_details,
        query_complexity=final_state.get("query_complexity"),
        original_question=final_state.get("original_question"),
        rephrased_question=final_state.get("user_question") if final_state.get("original_question") else None,
        chat_history_used=final_state.get("chat_history_used"),
        query_plan=final_state.get("query_plan"),
        suggested_questions=final_state.get("suggested_questions", [])
    )
    return response

static_dir = os.path.join(os.path.dirname(__file__), "static")
if not os.path.exists(static_dir):
    os.makedirs(static_dir)

app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")
