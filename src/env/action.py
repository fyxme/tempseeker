from dataclasses import dataclass

@dataclass
class ActionHolder(object):
    action: str
    outcome: str
    ran_successfully: bool
    exit_code: int

