from fastapi import APIRouter

from app.schemas.startup_schema import InstanceStartBody
from app.services import startup_service

router = APIRouter()


@router.get("/settings/instance-start")
def get_instance_start():
    return startup_service.get_instance_start()


@router.put("/settings/instance-start")
def put_instance_start(body: InstanceStartBody):
    return startup_service.put_instance_start(body.wait_seconds)
