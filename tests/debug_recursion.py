import sys
import os
from unittest.mock import MagicMock, patch

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.agent.nodes import query_generator
from app.agent.state import AgentState

def test_recursion_crash():
    print("Testing Recursion Logic...")
    
    # State simulating a failure needing recursion
    state = {
        "user_question": "complex question",
        "session_id": "test_session",
        "steps": ["Step 1"],
        "execution_error": "Syntax error near WHERE",
        "recursion_depth": 0,
        "chat_history": []
    }
    
    # Mock LLM and Database
    with patch("app.agent.nodes.llm") as mock_llm, \
         patch("app.agent.nodes.get_chat_history") as mock_history, \
         patch("app.agent.nodes.default_schema_info") as mock_schema:
         
        mock_response = MagicMock()
        mock_response.content = "```sql\nSELECT * FROM recursed;\n```"
        mock_llm.invoke.return_value = mock_response
        
        mock_history.return_value = "User: Hi\nAI: Hello"
        mock_schema.get_schema.return_value = "Schema..."
        
        try:
            result = query_generator(state)
            print("Recursion executed successfully.")
            print("Steps:", result.get("steps"))
            print("Depth:", result.get("recursion_depth"))
        except Exception as e:
            print(f"CRASHED: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    test_recursion_crash()
