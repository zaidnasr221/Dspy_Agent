"""One model call of the pipeline: the backend reply, checked against the stage's Pydantic model."""

import copy

from pydantic import ValidationError

def drop_empty_extra_keys(model, output):
    """A reply key the schema does not know, holding no value (null/empty), carries no reading:
    drop it instead of rejecting the whole page. Unknown keys WITH a value still fail validation."""
    try:
        model.model_validate(output)
        return output
    except ValidationError as error:
        problems = error.errors()
    if not problems or any(
        p['type'] != 'extra_forbidden' or p.get('input') not in (None, '', [], {}) for p in problems
    ):
        return output
    output = copy.deepcopy(output)
    for problem in problems:
        *path, key = problem['loc']
        holder = output
        for step in path:
            holder = holder[step]
        holder.pop(key, None)
    return output

def execute_typed(backend, task, prompt, model, folder):
    """The backend's reply (budget, raw receipt and retries stay with the backend and the queue), its output
    without empty unknown keys; a reply the model does not accept raises its ValidationError."""
    reply = backend.execute(task, prompt, model.model_json_schema(), folder)
    output = drop_empty_extra_keys(model, reply['output'])
    model.model_validate(output)
    return dict(reply, output=output)
