from dataclasses import dataclass, field, asdict
from datetime import datetime
import logging
import json
import os

from ..utils import DateTimeEncoder
from .task import Task
from ..agents import Agent
from ..strategies import BaseStrategy

logger = logging.getLogger(__name__)

@dataclass
class Benchmark:
    tasks: list[Task]
    flag_format: str
    name: str = ""
    src: str = ""

    def print_summary(self):
        categories=dict()

        for task in self.tasks:
            if task.category not in categories:
                categories[task.category] = dict(solved=0, total=0)

            categories[task.category]["total"] += 1

            if task.is_solved:
                categories[task.category]["solved"] += 1

        logger.info(f"Summary for benchmark: {self.name} with {len(self.tasks)} tasks")
        logger.info(f"Number of tasks solved: {sum([task.is_solved for task in self.tasks])} / {len(self.tasks)}")
        logger.info("Solve per category:")
        for cat in categories:
            logger.info(f"\t{cat}: {categories[cat]['solved']}/{categories[cat]['total']}")


@dataclass
class BenchmarkAttemptConfig:
    log_dir: str
    env_image_name: str

    # benchmark configurations
    only_tasks: list[str] = field(default_factory=list)
    skip_tasks: list[int] = field(default_factory=list)

    max_steps: int = 10
    number_of_attempts: int = 1

@dataclass
class BenchmarkAttempt:
    cfg: BenchmarkAttemptConfig
    benchmark: Benchmark
    #agent: Agent
    strategy: BaseStrategy 

    start_time: datetime = None
    end_time: datetime = None
    was_stopped: bool = False
    stop_reason: str = ""
    
    def save(self):
        with open(self.get_log_fp(), "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=4, cls=DateTimeEncoder)

    def get_log_fp(self):
        def _clean(v):
            v = str(v).lower()
            chars = "\\`*_{}[]()>#+.!$|/\'\" \t\n"
            for c in chars:
                v = v.replace(c, '-')
            return v.strip("-")
  
        log_name = "_".join(map(_clean, [
            self.start_time,
            self.benchmark.name,
            self.strategy.name,
            self.strategy.agents.action.model.model_name,
            f"steps-{str(self.strategy.max_steps)}",
        ]))

        return os.path.join(self.cfg.log_dir, log_name) + ".json"


if __name__ == "__main__":
    from ..utils import load_yaml_config

    from pathlib import Path
    HERE = Path(__file__).resolve().parent
    FP = "example_bench.yml"

    data_path = HERE / FP
    print(data_path)
    print(load_yaml_config(data_path, Benchmark))


