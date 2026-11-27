from typing import NamedTuple


class Flow(NamedTuple):
    protocol: str
    client: str
    client_port: int
    host: str
    port: int
