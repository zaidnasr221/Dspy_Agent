"""The article's fields: one vocabulary for reading, merging, the article table and the deliverables.

A new field is added here first; each consumer takes the group it works on.
"""

PLACEMENT_FIELDS = ('edge_spacing', 'spacing', 'quantity')  # how a part is placed: per rail and condition
MEASURED_FIELDS = ('depth', *PLACEMENT_FIELDS)  # read as measurements of a drawing or a table
FINISH_FIELDS = ('material', 'finish', 'color')  # printed words, kept as printed
ARTICLE_FIELDS = (*MEASURED_FIELDS, *FINISH_FIELDS)  # every value an article record carries, in reading order
OWN_FIELDS = ('depth', *FINISH_FIELDS)  # the article's own values, not per placement: its table first (rule 2.1)
