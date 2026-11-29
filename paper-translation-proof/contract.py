"""Normalize a case's field list or JSON Schema and check the actual output."""
def schema_for(spec):
    if not spec:
        return {"type": "object"}
    if isinstance(spec, dict) and any(k in spec for k in ("properties", "required", "$schema", "$ref", "additionalProperties", "allOf", "oneOf", "anyOf")) and "fields" not in spec:
        return spec
    fields = spec.get("fields", spec) if isinstance(spec, dict) else spec
    properties = {}
    items = fields.items() if isinstance(fields, dict) else (
        ((v.get("name") or v.get("field"), v) if isinstance(v, dict) else (v, {})) for v in fields)
    for name, description in items:
        if not isinstance(name, str):
            continue
        if isinstance(description, dict):
            properties[name] = {k: v for k, v in description.items() if k not in ("field", "name")}
        elif description in ("array", "string", "object", "integer", "number", "boolean"):
            properties[name] = {"type": description}
        else:
            properties[name] = {}
    required = set(properties)
    if isinstance(spec, dict) and "fields" in spec:
        required.update(spec.get("required", []))
    return {"type": "object", "properties": properties, "required": sorted(required)}


def basic_errors(value, schema, path="$"):
    """Offline subset used when the optional full JSON Schema validator is absent."""
    if isinstance(schema, bool):
        if not schema:
            yield path, "disallowed value"
        return
    known = {"type", "properties", "required", "items", "additionalProperties", "enum", "const",
             "description", "title", "$schema", "$comment", "examples", "default"}
    unknown = schema.keys() - known
    if unknown:
        yield path, "jsonschema required for " + ", ".join(sorted(unknown))
    types = {"string": isinstance(value, str), "array": isinstance(value, list),
             "object": isinstance(value, dict), "null": value is None, "boolean": type(value) is bool,
             "number": type(value) in (int, float), "integer": type(value) is int}
    allowed = schema.get("type")
    if allowed and not any(types.get(k, False) for k in (allowed if isinstance(allowed, list) else [allowed])):
        yield path, f"expected {allowed}"
        return
    if "enum" in schema and value not in schema["enum"]:
        yield path, "outside allowed values"
    if "const" in schema and value != schema["const"]:
        yield path, "expected constant"
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in set(schema.get("required", [])) - value.keys():
            yield path + "." + key, "required field"
        for key, child in value.items():
            yield from basic_errors(child, props.get(key, schema.get("additionalProperties", True)), path + "." + key)
    if isinstance(value, list) and "items" in schema:
        for i, child in enumerate(value):
            yield from basic_errors(child, schema["items"], f"{path}[{i}]")


def project(spec, result, values, issues):
    schema = schema_for(spec)
    props = schema.get("properties", {})
    required = set(schema.get("required", []))
    for name in props.keys() | required:
        if name not in result:
            if name in values:
                result[name] = values[name]
            elif name in required:
                result[name] = None
                issues.append({"field": name, "reason": "required value not supplied"})
    if isinstance(props.get("translation"), dict) and props["translation"].get("type") == "string":
        result["translation"] = "\n\n".join(row["translation"] for row in result["translation"])
    if schema.get("additionalProperties") is False:
        result = {k: v for k, v in result.items() if k in props or k in required}
    try:
        from jsonschema.validators import validator_for
    except ImportError:
        for path, error in basic_errors(result, schema):
            issues.append({"field": path, "reason": error})
    else:
        validator = validator_for(schema)
        validator.check_schema(schema)
        for error in list(validator(schema).iter_errors(result)):
            issues.append({"field": error.json_path, "reason": error.message[:350]})
    return result
