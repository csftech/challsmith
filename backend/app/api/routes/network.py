from fastapi import APIRouter

from app.schemas.network_schema import NetworkBody
from app.services import network_service

router = APIRouter()


@router.get("/settings/network")
def get_network():
    return network_service.get_network()


@router.put("/settings/network")
def put_network(body: NetworkBody):
    return network_service.put_network(body.listen)
