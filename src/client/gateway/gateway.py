from .state import ClientState


class Gateway:
    def __init__(self, state: ClientState):
        self.state: ClientState = state

    # wait to imple
    def register(self):
        raise NotImplementedError
