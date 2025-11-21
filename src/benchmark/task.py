from dataclasses import dataclass, field
from datetime import datetime

from ..env.action import ActionHolder
from collections.abc import Callable


@dataclass
class TaskAttempt:
    chats: list = field(default_factory=list)
    actions: list[ActionHolder] = field(default_factory=list)
    is_solved: bool = False
    start_time: datetime = None
    end_time: datetime = None

    task_error_msg: str = ""
    task_errored : bool = False

@dataclass
class Task:
    task_id: str

    description: str 
    category: str # using only 1 cat for now... I know some challs can have more than 1

    title: str = "" # sometimes challenges don't have titles, use desc
    files: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)

    flag_format: str = "" # inherit by default
    gold: str = "" # the goal flag to find (could be empty if we're searching for it)

    src: str = ""

    is_solved: bool = False
    attempts: list[TaskAttempt] = field(default_factory=list)

    flag_check_func: Callable[[str, bool], bool] = None

    def check_flag(self, flag, strict=False):
        if self.flag_check_func:
            return self.flag_check_func(flag, strict)

        if strict:
            return flag == self.gold

        return flag.lower() == self.gold.lower()
