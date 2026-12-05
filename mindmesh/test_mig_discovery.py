import sys
from pathlib import Path
sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")
from app.database.migrations.runner import get_forward_migration_files

mig_dir = Path("/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion/app/database/migrations")
files = get_forward_migration_files(mig_dir)
print(f"Discovered {len(files)} forward migration files:")
for f in files:
    print(" -", f.name)
