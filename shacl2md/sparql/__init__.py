from importlib.resources import files

from rdflib.plugins.sparql import prepareQuery


def _load(name):
    return prepareQuery(files(__package__).joinpath(name).read_text(encoding="utf-8"))


GET_AUTHORS = _load("get_authors.sparql")
GET_CLASS = _load("get_class.sparql")
GET_CLASSES = _load("get_classes.sparql")
GET_SUBCLASSES = _load("get_subclasses.sparql")
GET_SUPERCLASSES = _load("get_superclasses.sparql")
GET_PROPERTIES = _load("get_properties.sparql")
GET_DATATYPES = _load("get_datatypes.sparql")
GET_VALUES = _load("get_values.sparql")
CLASS_EXISTS_CHECK = _load("class_exists_check.sparql")
