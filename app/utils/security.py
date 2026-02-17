import re
import sqlparse
from sqlalchemy import text


def explain_check(query: str) -> tuple[bool, str]:
    """
    Run EXPLAIN on the query to catch schema errors (bad columns, bad tables)
    without actually executing it.  Returns (ok, error_message).
    """
    from app.database.database import get_db
    db = next(get_db())
    try:
        db.execute(text(f"EXPLAIN {query}"))
        return True, ""
    except Exception as e:
        err = str(e).split("\n")[0]
        return False, f"Schema error: {err}"
    finally:
        db.close()


def validate_sql_query(query: str) -> tuple[bool, str]:
    """
    Validates that the SQL query is a read-only SELECT statement and contains no prohibited keywords.
    
    Args:
        query: The SQL query string to validate.
        
    Returns:
        A tuple (is_valid, error_message). if is_valid is True, error_message is empty.
    """
    if not query:
        return False, "Empty query."

    # 1. Parse using sqlparse to handle comments and formatting
    parsed = sqlparse.parse(query)
    if not parsed:
        return False, "Could not parse query."
    
    # Ensure single statement (though we might allow purely whitespace around it)
    if len(parsed) > 1:
        # Check if subsequent statements are just whitespace/comments
        for stmt in parsed[1:]:
            if stmt.value.strip():
                 return False, "Multi-statement queries are not allowed."

    statement = parsed[0]
    
    # 2. Check statement type - must be SELECT
    if statement.get_type().upper() != 'SELECT':
        return False, "Only SELECT queries are allowed."

    # 3. Regex check for prohibited keywords (case-insensitive)
    # List of keywords that modify data or schema
    prohibited_keywords = [
        r'\bINSERT\b', r'\bUPDATE\b', r'\bDELETE\b', r'\bDROP\b', r'\bALTER\b', 
        r'\bTRUNCATE\b', r'\bCREATE\b', r'\bEXEC\b', r'\bGRANT\b', r'\bREVOKE\b',
        r'\bCOMMIT\b', r'\bROLLBACK\b', r'\bREPLACE\b', r'\bMERGE\b', r'\bCALL\b',
        r'\bEXPLAIN\b', r'\bANALYZE\b', r'\bSHUTDOWN\b'
    ]
    
    normalized_query = query.upper()
    
    for pattern in prohibited_keywords:
        if re.search(pattern, normalized_query):
            return False, f"Prohibited keyword detected: {pattern.replace(r'\b', '').replace(r'\b', '')}"

    # 4. Check for system table access (pg_*)
    # Prevent access to system catalogs which could leak schema info or passwords
    if re.search(r'\bpg_', normalized_query.lower()): # pg_ prefix is common for postgres system tables
         return False, "Access to system tables is not allowed."

    # 5. EXPLAIN dry-run: catches non-existent columns, tables, bad joins, etc.
    ok, err = explain_check(query)
    if not ok:
        return False, err

    return True, ""
