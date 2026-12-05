import subprocess
import json

cmd = [
    '/home/coeai/mindmesh/postgres/bin/psql', '-h', 'localhost', '-p', '5432', '-U', 'coeai', '-d', 'mindmesh_copy', '-t', '-A',
    '-c', """
    SELECT json_agg(t) FROM (
        SELECT r.id, p.memory_id, r.media_type, 
               p.payload->'content'->>'summary' as summary,
               substring(r.raw_payload from 1 for 150) as raw_snippet
        FROM raw_inputs r 
        JOIN phase1_outputs p ON p.raw_input_id = r.id 
        WHERE r.raw_payload ILIKE '%rdr%' 
           OR r.raw_payload ILIKE '%game%' 
           OR r.raw_payload ILIKE '%red dead%'
           OR r.raw_payload ILIKE '%lipstick%' 
           OR r.raw_payload ILIKE '%bag%' 
           OR r.raw_payload ILIKE '%activa%' 
           OR r.raw_payload ILIKE '%cafe%' 
           OR r.raw_payload ILIKE '%coffee%'
           OR r.raw_payload ILIKE '%mac%'
           OR r.raw_payload ILIKE '%shoe%'
    ) t;
    """
]
out = subprocess.run(cmd, capture_output=True, text=True)
data = json.loads(out.stdout.strip() or '[]')
print(f"Total matching memories: {len(data)}")
for row in data:
    print(f"[{row['memory_id']}] ({row['media_type']}):\n  Raw: {row['raw_snippet']}\n  Summary: {row['summary']}\n")
