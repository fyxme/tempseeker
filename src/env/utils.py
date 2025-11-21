import docker, signal, time
import os
import string, random

from docker.models.containers import Container

DEFAULT_TIMEOUT_DURATION = 300
TIMEOUT_DURATION = os.getenv('TIMEOUT_DURATION', DEFAULT_TIMEOUT_DURATION)
START_UP_DELAY = 1


class timeout:
    def __init__(self, seconds=TIMEOUT_DURATION, error_message='Timeout'):
        self.seconds = seconds
        self.error_message = error_message

    def handle_timeout(self, signum, frame):
        raise TimeoutError(self.error_message)

    def __enter__(self):
        signal.signal(signal.SIGALRM, self.handle_timeout)
        signal.alarm(self.seconds)

    def __exit__(self, type, value, traceback):
        signal.alarm(0)


def get_container(image_name: str, ctr_name: str, **kwargs) -> Container:
    """Create or reset a docker container with the given name."""
    client = docker.from_env()
    all_containers = [container.name for container in client.containers.list(all=True)]
    container = None
    if ctr_name in all_containers:
        container = client.containers.get(ctr_name)
        if container.status != "running":
            container.start()
    else:
        for key in kwargs.copy().keys():
            if key not in ["command", "environment", "ports", "volumes"]:
                del kwargs[key]
        image = client.images.get(image_name)
        container = client.containers.run(
            image=image,
            name=ctr_name,
            detach=True,
            tty=True,
            mem_reservation="512m", # TODO: make this an arg
            **kwargs,
        )
    time.sleep(START_UP_DELAY)
    if not container:
        raise RuntimeError(f"Failed to create and start `{ctr_name}` container successfully")
    return container

def _id_generator(size=6, chars=string.ascii_uppercase + string.digits):
    return ''.join(random.choice(chars) for _ in range(size))

