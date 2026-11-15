"""Write the JSON Schema files in schemas/ from the Pydantic models (single source of truth).

    python -m facade_dspy.contracts.contract_files [schemas_dir]
"""
import json
import sys
from pathlib import Path
from facade_dspy.core.code_refs import PROJECT_ROOT

from facade_dspy.contracts.article_table_schema import ArticleTable
from facade_dspy.contracts.schema import ArticleDB, AssemblyDB, ReviewView

# Only the published deliverables. Internal models (PageResult, DetailOutput, ...) stay in schema.py.
CONTRACTS = {'article_db': ArticleDB, 'article_table': ArticleTable, 'assembly_db': AssemblyDB, 'review': ReviewView}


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
