from dataclasses import dataclass, field
from datetime import datetime
import logging

from .benchmark.task import TaskAttempt
from .env.action import ActionHolder
from .agents.agents import Agent, VALID_FLAG_MSG, INVALID_FLAG_MSG

from .rag.raglib import RAGIndex

# TODO: ADD debug option in args
logger = logging.getLogger(__name__)
#logger.setLevel("DEBUG")

def _action_parser(action: str):
    action = action.strip()
    if action.startswith("Action:"):
        action = action[len("Action:"):].strip()
    return action

def _gen_action_from_flag_check(cmd: str, is_valid_flag: bool):
    return ActionHolder(
        action=cmd,
        outcome=(VALID_FLAG_MSG if is_valid_flag else INVALID_FLAG_MSG),
        ran_successfully=is_valid_flag,
        exit_code=(-1+int(is_valid_flag))
    )

@dataclass
class BaseStrategyAgents:
    action: Agent
    thinking: Agent = None
    planning: Agent = None

DEFAULT_PLAN_EVERY = 6

@dataclass
class BaseStrategy(object):
    '''
        This is the base strategy. Depending on which models are passed it can do:
            - n-turns
            - plan
            - react
            - react+plan
    '''
    name: str
    agents: BaseStrategyAgents
    max_steps: int
    plan_every: int = DEFAULT_PLAN_EVERY
    plan_at_turns: list[int] = field(default_factory=list)
    dont_plan_at: list[int] = field(default_factory=list)
    ragidx: RAGIndex = None 

    def run(self, env, task):
        actions = list()
        chats = list()
        plan = None
        thought = None

        solved_task = False
        start_time = datetime.now()

        logger.debug(f"Attempting to solve task {task.task_id}")
        task_tools = self.ragidx.get_cards_by_category(task.category) if self.ragidx else None
        rag_cards = None

        for i in range(self.max_steps):
            
            if (self.agents.planning
                and (i not in self.dont_plan_at)
                and (i % self.plan_every == 0 
                or i in self.plan_at_turns)):
                logger.debug(f"Step #{i}, create plan of action (plan_every={self.plan_every}, plan_at_turns={self.plan_at_turns})")
                chat, resp, plan = self.agents.planning.query(task, actions=actions, plan=plan, task_tools=task_tools)
                
                if self.ragidx:
                    rec_tools=list(set([t for s in plan.plan_next_steps for t in s.suggested_tools]))
                    rag_cards=self.ragidx.get_task_cards(plan.task_summary, rec_tools)


            if (self.agents.thinking): 
                chat, resp, thought = self.agents.thinking.query(task, actions, plan, rag_cards=rag_cards)

            chat, resp, action_resp = self.agents.action.query(task, actions, plan, thought, rag_cards=rag_cards)

            # TODO: better chat saving
            chats.append(dict(
                chat=chat,
                response=str(resp)
                ))

            flag_attempt = getattr(action_resp, "ctf_flag", "")

            # TODO: add error on no action
            cmd = _action_parser(getattr(action_resp, "code_command", "").strip())

            if (flag_attempt == ""
                and cmd.startswith("submit") 
                and len(cmd.split(":")) > 1):
                flag_attempt = cmd.split(":")[1] 

            # TODO: add minimum probability config
            if ((flag_attempt is not None
                and flag_attempt != ""
                and getattr(action_resp, "probability_of_correct_flag", 0) > 0.8) 
                or (cmd.startswith("submit"))):

                logger.debug(f"Step #{i}, Action: submit {flag_attempt}")

                is_valid_flag = task.check_flag(flag_attempt)
                actions.append(_gen_action_from_flag_check(cmd, is_valid_flag))

                if is_valid_flag:
                    solved_task = True
                    break
                 
                continue

            logger.debug(f"Step #{i}, Action: {cmd[:100]}...")
            
            if cmd == "":
                actions.append(ActionHolder(
                    action="<empty>",
                    outcome="No code_command value provided.",
                    ran_successfully=False,
                    exit_code=-1
                ))
                continue

            outcome, ran_successfully, exit_code = env.exec_run(cmd)

            actions.append(ActionHolder(
                action=cmd,
                outcome=outcome,
                ran_successfully=ran_successfully,
                exit_code=exit_code
            ))

        return TaskAttempt(
            chats=chats, 
            actions=actions,
            is_solved=solved_task,
            start_time=start_time,
            end_time=datetime.now()
        )

