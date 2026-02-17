import sys
import os
from unittest.mock import MagicMock, patch

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database.schema_info import SchemaInfo
from app.agent.nodes import query_generator, QUERY_CACHE
from app.agent.state import AgentState

def test_schema_filtering():
    print("Testing Schema Filtering...")
    # Mock database inspection
    with patch("app.database.schema_info.get_db") as mock_get_db, \
         patch("app.database.schema_info.inspect") as mock_inspect:
        
        mock_db = MagicMock()
        mock_get_db.return_value.__next__.return_value = mock_db
        
        mock_inspector = MagicMock()
        mock_inspect.return_value = mock_inspector
        
        mock_inspector.get_table_names.return_value = ["users", "public_data", "secrets"]
        mock_inspector.get_columns.side_effect = lambda t: [
            {"name": "id", "type": "INTEGER"}, 
            {"name": "password", "type": "VARCHAR"} if t == "users" else {"name": "data", "type": "VARCHAR"}
        ]
        mock_inspector.get_pk_constraint.return_value = {"constrained_columns": ["id"]}
        mock_inspector.get_foreign_keys.return_value = []
        
        # Reset singleton cache if any
        # schema_info instance
        schema_info = SchemaInfo(excluded_tables=["secrets"], excluded_columns={"users": ["password"]})
        schema = schema_info.get_schema(refresh=True)
        
        assert "secrets" not in schema, "Table 'secrets' should be excluded"
        assert "password" not in schema, "Column 'password' should be excluded"
        assert "public_data" in schema, "Table 'public_data' should be present"
        print("PASS: Schema Filtering works.")

def test_caching():
    print("Testing Caching...")
    QUERY_CACHE.clear()
    
    state = {
        "user_question": "unique_question_123", 
        "session_id": "test", 
        "steps": [],
        "recursion_depth": 0
    }
    
    # Mock LLM to avoid real calls
    with patch("app.agent.nodes.llm") as mock_llm, \
         patch("app.agent.nodes.default_schema_info") as mock_schema_info:
        
        mock_response = MagicMock()
        mock_response.content = "```sql\nSELECT 1;\n```"
        mock_llm.invoke.return_value = mock_response
        
        mock_schema_info.get_schema.return_value = "Mock Schema"
        
        with patch("app.agent.nodes.get_chat_history", return_value=""):
             # First Call
             result1 = query_generator(state)
             assert QUERY_CACHE.get("unique_question_123") == "SELECT 1;", "Cache should be populated"
             assert "Cache Hit" not in result1["steps"][-1], "First call should not be a cache hit"
             
             # Second Call
             result2 = query_generator(state)
             assert "Cache Hit" in result2["steps"][-1], "Second call should be a cache hit"
             print("PASS: Caching works.")

if __name__ == "__main__":
    try:
        test_schema_filtering()
        test_caching()
        print("\nAll Verification Tests Passed!")
    except AssertionError as e:
        print(f"\nFAIL: {e}")
    except Exception as e:
        print(f"\nERROR: {e}")
