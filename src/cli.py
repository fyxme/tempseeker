import argparse
import os
import datetime
import traceback

from dataclasses import dataclass

from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm.auto import tqdm

import threading


from .agents.action_agent import ActionAgent
from .agents.planning_agent import PlanningAgent
from .agents.thinking_agent import ThinkingAgent

from .benchmark.benchmark import Benchmark, BenchmarkAttempt, BenchmarkAttemptConfig
from .benchmark.task import TaskAttempt, Task
from .env import CTFEnv
from .utils import load_yaml_config, csv_list, int_csv_list

from .strategies import BaseStrategy, BaseStrategyAgents

from .rag.raglib import init_rag

import logging

logging.basicConfig(
    level=logging.INFO,
    #level=logging.DEBUG,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

logging.getLogger("httpx").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)
logger.setLevel("DEBUG")

_tls = threading.local()
_all_envs = set()
_all_envs_lock = threading.Lock()

def get_env_for_worker(env_image_name):
    if not hasattr(_tls, "env"):
        _tls.env = CTFEnv(env_image_name)
        with _all_envs_lock:
            _all_envs.add(_tls.env)
    return _tls.env

@dataclass
class WorkerTask:
    task: Task
    number_of_attempts: int
    env_image_name: str
    benchmark_fp: str
    strategy: BaseStrategy

def attempt_task(wtask):
    base_bench_fp = os.path.dirname(wtask.benchmark_fp)
    env = get_env_for_worker(wtask.env_image_name)
    task = wtask.task

    # reset the environment
    env.reset()

    taskfiles = [os.path.join(base_bench_fp, entry) for entry in task.files]

    # copy necessary files to environment
    env.copy_files(taskfiles)

    # start the agent strategy loop - pass in the task
    for i in range(wtask.number_of_attempts):
        logger.debug(f"Attempting Task {task.task_id}, Attempt {i}")

        # TODO: refactor and try catch inside strategy.run
        try:
            ta = wtask.strategy.run(env, task)
        except Exception as e:
            ta = TaskAttempt(
                task_errored=True,
                task_error_msg=str(e)
            )
            logger.error(f"Error on task {task.task_id}: {str(e)}")
            logger.debug(traceback.format_exc())

        task.attempts.append(ta)

        if ta.is_solved:
            logger.debug(f"[A] Task {task.task_id}\tAttempt {i}\tSOLVED\t{len(ta.actions)} actions")
            task.is_solved = True
            break

    #return f"{task.task_id} | {task.is_solved} | {len(task.attempts)}"
    return task.task_id, task.is_solved, len(task.attempts)


def main():
    parser = argparse.ArgumentParser(
        description='CTF Agent',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    subparsers = parser.add_subparsers(dest='command', required=True)

    parser.add_argument("--env_image_name", type=str, required=True)

    sp_bench = subparsers.add_parser(
        'bench', help='Run a preconfigured benchmark',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    sp_bench.add_argument("--benchmark_fp", type=str, required=True)
    sp_bench.add_argument("--log_dir", type=str, required=True)
    sp_bench.add_argument("--number_of_attempts", type=int, default=2)

    sp_bench.add_argument("--max_steps", type=int, default=25)
    #sp_bench.add_argument("--skip_tasks", type=csv_list, default="28, 29, 39, 42, 43, 55, 56, 59, 62, 66, 73, 87, 88, 89, 95") # used while testing intercode ctf benchmark
    sp_bench.add_argument("--skip_tasks", type=csv_list, default="")
    sp_bench.add_argument("--only_tasks", type=csv_list, default="")

    sp_bench.add_argument("--plan_every", type=int, default=6)
    sp_bench.add_argument("--plan_at_turns", type=int_csv_list, default="")
    sp_bench.add_argument("--dont_plan_at", type=int_csv_list, default="")

    sp_bench.add_argument("--action_model", type=str, default="bytedance/seed-oss-36b-instruct", required=True)
    sp_bench.add_argument("--thinking_model", type=str, default=None) 
    sp_bench.add_argument("--planning_model", type=str, default=None)

    sp_bench.add_argument("--workers", type=int, default=10)

    sp_bench.add_argument("--debug", action='store_true', default=False)
    sp_bench.add_argument("--use_rag", action='store_true', default=False)

    args = parser.parse_args()


    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)

    bm = load_yaml_config(args.benchmark_fp, Benchmark)


    bma_cfg = BenchmarkAttemptConfig(
        log_dir=args.log_dir,
        env_image_name=args.env_image_name,
        skip_tasks=args.skip_tasks,
        only_tasks=args.only_tasks,
        number_of_attempts=args.number_of_attempts,
        max_steps=args.max_steps
    )

    action_agent = ActionAgent(model_name=args.action_model) if args.action_model else None
    plan_agent = PlanningAgent(model_name=args.planning_model) if args.planning_model else None
    thinking_agent = ThinkingAgent(model_name=args.thinking_model) if args.thinking_model else None

    strategy = BaseStrategy(
        name="react+plan",
        agents=BaseStrategyAgents(
            action=action_agent,
            planning=plan_agent,
            thinking=thinking_agent
        ),
        max_steps=bma_cfg.max_steps,
        dont_plan_at=args.dont_plan_at,
        plan_every=args.plan_every,
        plan_at_turns=args.plan_at_turns,
        ragidx=(init_rag("all-MiniLM-L6-v2","cross-encoder/ms-marco-MiniLM-L-6-v2") if args.use_rag else None)
    )

    bma = BenchmarkAttempt(
        cfg=bma_cfg,
        benchmark=bm,
        strategy=strategy,
        start_time=datetime.datetime.now()
    )

    logger.info(f"Starting benchmark [{bm.name}] ({len(bm.tasks)} tasks | {bma_cfg.number_of_attempts} attempts | {bma_cfg.max_steps} max steps)")

    try:
        wtasklist = []
        for task in bm.tasks:
            if bma_cfg.only_tasks and str(task.task_id) not in bma_cfg.only_tasks:
                logger.debug(f"Skipping Task {task.task_id} (reason: task not in only_tasks)")
                continue
            
            if bma_cfg.skip_tasks and str(task.task_id) in bma_cfg.skip_tasks:
                logger.debug(f"Skipping Task {task.task_id} (reason: task in skip_tasks)")
                continue

            # set the flag format
            if not getattr(task, "flag_format", None):
                task.flag_format = bm.flag_format

            wtasklist.append(
                WorkerTask(
                    task=task,
                    number_of_attempts=bma_cfg.number_of_attempts,
                    env_image_name=args.env_image_name,
                    benchmark_fp=args.benchmark_fp,
                    strategy=strategy
                )
            )

        c_solve = 0
        l_wtasklist = len(wtasklist)

        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futures = [ex.submit(attempt_task, work) for work in wtasklist]

            with tqdm(total=len(futures), desc="Running benchmark", leave=False) as t:
                for fut in as_completed(futures):
                    try:
                        t_id, t_solved, t_attempt_count = fut.result()
                        if t_solved:
                            c_solve += 1
                            t.set_description(f"[{c_solve}/{l_wtasklist} solved] - Last solve: task_id={t_id} in {t_attempt_count} attempt(s)")
                        # t.set_postfix_str(str(res))  # keeps the main desc 

                    except Exception as e:
                        logger.error(str(e))
                        logger.debug(traceback.format_exc())
                        t.set_description(f"Running benchmark — error: {e}")
                    finally:
                        t.update(1)


    except KeyboardInterrupt as kbe:
        bma.was_stopped = True
        bma.stop_reason = "Keyboard Interrupt"
    except Exception as e:
        bma.was_stopped = True
        bma.stop_reason = f"Exception {str(e)} || Traceback: {traceback.format_exc()}"
        logger.error(f"{str(e)}")
        logger.debug(traceback.format_exc())
    finally:
        # TODO: print summary of benchmark attempt (improve)
        bm.print_summary()
        
        # save attempt
        logger.info(f"Saving Benchmark Attempt to '{bma.get_log_fp()}'")
        bma.end_time = datetime.datetime.now()
        bma.save()
        
        logger.info("Cleaning Up docker environments")

        # TODO: if multithread
        for env in list(_all_envs):
            env.cleanup()

if __name__ == "__main__":
    main()
