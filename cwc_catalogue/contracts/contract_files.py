"""Write the JSON Schema files in schemas/ from the Pydantic models (single source of truth).

python -m cwc_catalogue.contracts.contract_files [schemas_dir]
"""

import json
import sys
from pathlib import Path
from cwc_catalogue.core.code_refs import PROJECT_ROOT

from cwc_catalogue.contracts.published_schema import ArticleDB, AssemblyDB

# Only the published deliverables. Internal models (PageResult, DetailOutput, ...) stay in schema.py.
CONTRACTS = {'article_db': ArticleDB, 'relation_db': AssemblyDB}

def render(model):
    return json.dumps(model.model_json_schema(), indent=2, ensure_ascii=False) + '\n'

def write(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, model in CONTRACTS.items():
        (directory / f'{name}.schema.json').write_text(render(model), encoding='utf-8', newline='\n')
    return sorted(CONTRACTS)

if __name__ == '__main__':
    print(write(sys.argv[1] if len(sys.argv) > 1 else PROJECT_ROOT / 'schemas'))
