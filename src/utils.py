from dataclasses import fields, is_dataclass
from typing import get_origin, get_args
import yaml
import json
from datetime import date, datetime

# TODO: cleanup these 2
def dc_from_namespace(cls, ns, *, ignore_none: bool = False):
    data = vars(ns)
    wanted = {f.name for f in fields(cls)}
    picked = {}
    for k in wanted:
        if k in data:
            v = data[k]
            if ignore_none and v is None:
                # skip so the dataclass' own default remains in effect
                continue
            picked[k] = v
    return cls(**picked)

def dc_from_dict(cls, data):
    if is_dataclass(cls) and isinstance(data, dict):
        kwargs = {}
        for f in fields(cls):
            name = f.name
            tp = f.type
            if name not in data:
                continue
            val = data[name]
            origin = get_origin(tp)
            if origin is list:
                item_type = get_args(tp)[0]
                kwargs[name] = [dc_from_dict(item_type, v) if is_dataclass(item_type) else v for v in val]
            elif is_dataclass(tp):
                kwargs[name] = dc_from_dict(tp, val)
            else:
                kwargs[name] = val
        return cls(**kwargs)
    else:
        return data

def load_yaml_config(path: str, dc):
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return dc_from_dict(dc, data)

class DateTimeEncoder(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, (datetime, date)):
            return o.isoformat()
        return super().default(o)

def csv_list(s):
    return [x.strip() for x in s.split(',') if x.strip()]

def int_csv_list(s):
    return [int(v) for v in csv_list(s)]

