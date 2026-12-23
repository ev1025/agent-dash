"""app.state에 둔 것을 처리기에 준다(Depends). async인 까닭: 보통 함수면 FastAPI가 요청마다 스레드 풀을 한 번 더 거친다"""
from fastapi import Request

from app.core.security import Gate
from app.services.dataset_service import Datasets
from app.services.flow_service import Runs
from app.services.job_service import Jobs
from app.services.policy_service import Policy
from app.services.public_docs_service import Docs
from app.services.synth_service import Synth
from app.services.turn_service import Runner, Store
from app.services.video_service import Video


async def get_cfg(request: Request) -> dict:
    return request.app.state.cfg


async def get_gate(request: Request) -> Gate:
    return request.app.state.gate


async def get_store(request: Request) -> Store:
    return request.app.state.store


async def get_policy(request: Request) -> Policy:
    return request.app.state.policy


async def get_runner(request: Request) -> Runner:
    return request.app.state.runner


async def get_job_runner(request: Request) -> Jobs:
    return request.app.state.jobs


async def get_runs(request: Request) -> Runs:
    return request.app.state.flows


async def get_synth_tab(request: Request) -> Synth:
    return request.app.state.synth


async def get_docs(request: Request) -> Docs:
    return request.app.state.docs


async def get_video_tab(request: Request) -> Video:
    return request.app.state.video


async def get_dsets(request: Request) -> Datasets:
    return request.app.state.datasets
