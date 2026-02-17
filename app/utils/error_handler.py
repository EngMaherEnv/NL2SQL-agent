from fastapi import Request, status
from fastapi.responses import JSONResponse
import logging
import traceback

class AgentError(Exception):
    """Base class for agent-related errors"""
    def __init__(self, message: str, user_message: str = None, active_agent: str = None):
        self.message = message
        self.user_message = user_message or "An internal error occurred."
        self.active_agent = active_agent
        super().__init__(self.message)

class LLMContextError(AgentError):
    """Raised when LLM context window is exceeded or token limit reached"""
    def __init__(self, message: str, active_agent: str = None):
        super().__init__(message, "The conversation is too long. I need to start fresh.", active_agent)

class DatabaseError(AgentError):
    """Raised when database query fails"""
    def __init__(self, message: str, active_agent: str = None):
        super().__init__(message, "I couldn't access the information you requested. Please try again later.", active_agent)

class SecurityError(AgentError):
    """Raised when a security violation is detected"""
    def __init__(self, message: str, active_agent: str = None):
        super().__init__(message, "I cannot fulfill that request for security reasons.", active_agent)

async def global_exception_handler(request: Request, exc: Exception):
    logger = logging.getLogger("uvicorn.error")
    
    if isinstance(exc, AgentError):
        logger.error(f"Agent Error ({type(exc).__name__}): {exc.message} | User Msg: {exc.user_message}")
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "detail": exc.user_message,
                "error_code": type(exc).__name__,
                "internal_log": exc.message
            }
        )
    
    error_str = str(exc)
    
    if "context_length_exceeded" in error_str:
         return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "detail": "The conversation is too long. Please refresh to start a new session.",
                "error_code": "LLMContextError"
            }
        )

    logger.error(f"Unhandled Exception: {exc}")
    traceback.print_exc()
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "An unexpected system error occurred. Our team has been notified.",
            "error_code": "InternalServerError"
        }
    )
