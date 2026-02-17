from sqlalchemy import inspect, text
from app.database.database import get_db
from app.utils.logging_utils import logger
from typing import List, Dict, Any, Optional

class SchemaInfo:
    def __init__(self, excluded_tables: List[str] = None, excluded_columns: Dict[str, List[str]] = None):
        """
        Initialize SchemaInfo with optional exclusions.

        :param excluded_tables: List of table names to hide from the LLM.
        :param excluded_columns: Dictionary mapping table names to lists of columns to hide.
        """
        self.excluded_tables = [t.lower() for t in (excluded_tables or [])]
        self.excluded_columns = {t.lower(): [c.lower() for c in cols] for t, cols in (excluded_columns or {}).items()}
        self._schema_cache = None

    def _get_sample_values(self, db, table_name: str, col_name: str, col_type: str, limit: int = 3) -> str:
        """Fetch a few distinct sample values for a column to show the LLM."""
        try:
            result = db.execute(
                text(f'SELECT DISTINCT "{col_name}" FROM "{table_name}" WHERE "{col_name}" IS NOT NULL LIMIT {limit}')
            )
            values = [row[0] for row in result.fetchall()]
            if not values:
                return ""
            # Format values: quote strings, leave numbers raw
            formatted = []
            for v in values:
                if isinstance(v, (int, float)):
                    formatted.append(str(v))
                else:
                    s = str(v)
                    if len(s) > 30:
                        s = s[:27] + "..."
                    formatted.append(f"'{s}'")
            return f" e.g. {', '.join(formatted)}"
        except Exception:
            return ""

    def get_schema(self, refresh: bool = False) -> str:
        """
        Returns the formatted schema string for the LLM prompt.
        Includes sample values for each column so the LLM understands data types and formats.
        """
        if self._schema_cache and not refresh:
            return self._schema_cache

        db = next(get_db())
        inspector = inspect(db.bind)

        schema_text = []

        try:
            table_names = inspector.get_table_names()

            for table_name in table_names:
                if table_name.lower() in self.excluded_tables:
                    continue

                columns = inspector.get_columns(table_name)
                pk_constraint = inspector.get_pk_constraint(table_name)
                pks = pk_constraint.get('constrained_columns', [])

                col_defs = []
                for col in columns:
                    col_name = col['name']
                    # Check if column is excluded
                    if col_name.lower() in self.excluded_columns.get(table_name.lower(), []):
                        continue

                    col_type = str(col['type'])

                    attrs = []
                    if col_name in pks:
                        attrs.append("PK")

                    attr_str = f" ({', '.join(attrs)})" if attrs else ""
                    samples = self._get_sample_values(db, table_name, col_name, col_type)
                    col_defs.append(f"`{col_name}` ({col_type}){attr_str}{samples}")

                schema_text.append(f"* **{table_name}**: {', '.join(col_defs)}")

            # Process Foreign Keys separately to clearly list relationships
            schema_text.append("\n**Relationships (Foreign Keys):**")
            for table_name in table_names:
                 if table_name.lower() in self.excluded_tables:
                    continue

                 fks = inspector.get_foreign_keys(table_name)
                 for fk in fks:
                     referred_table = fk['referred_table']
                     if referred_table.lower() in self.excluded_tables:
                         continue

                     constrained_columns = ", ".join(fk['constrained_columns'])
                     referred_columns = ", ".join(fk['referred_columns'])
                     schema_text.append(f"* `{table_name}.{constrained_columns}` -> `{referred_table}.{referred_columns}`")

            self._schema_cache = "\n".join(schema_text)
            return self._schema_cache

        except Exception as e:
            logger.error(f"Error inspecting schema: {e}")
            return "Error retrieving database schema."
        finally:
            db.close()

# Global instance with default exclusions
default_schema_info = SchemaInfo(
    excluded_tables=["alembic_version", "chat_sessions", "chat_messages", "query_cache"],
    excluded_columns={
        "customers": ["email", "phone", "driver_license", "national_id"],
        "payments": ["card_number", "card_expiry"],
    }
)
