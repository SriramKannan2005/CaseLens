"""Procedure help on an examination form: what the approved documents say about one field.

The question is made from the form's own definition and from nothing else, so no word of a case
can reach the search, the model or the knowledge base log. The answer rules are those of the
knowledge base: a quote counts only if it is word for word on the page it names, and without
one the answer is "not found in the sources".
"""

from caselens import forms

ABOUT = ("What the approved documents say about a field of this form. Only the field's name is searched"
         " for, never anything that was typed in this case. It does not say what to record, and it is"
         " not the laboratory's own procedure unless that document was approved here.")


def topics(form):
    """The fields that help can be asked for, by label."""
    return [f["label"] for f in form["fields"]]


def question(form, label):
    """The fixed question for one field of a supported form."""
    if form != forms.definition(form["id"]) or label not in topics(form):
        raise ValueError("choose a field of this form")
    return f"What do the sources say about {label} in {form['title']} work?"


def find(base, form, label):
    """The pages that match the field's name, best first."""
    question(form, label)  # refuses anything that is not a field
    return base.search(f"{form['title']} {label}")
