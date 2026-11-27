import os
import subprocess
from functools import partial


def vpn_output(container, *command):
    if container:
        command = ("docker", "exec", container, *command)
    result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=5)
    return result.stdout


def container_namespace(container):
    pid = vpn_output(None, "docker", "inspect", "--format", "{{.State.Pid}}", container).strip()
    if int(pid) <= 0:
        raise ValueError("The AWG container is stopped.")
    return f"/proc/{pid}/ns/net"


class ContainerNetwork:
    def __init__(self, container):
        self.container = container
        self.accounting_namespace = None

    def runner(self):
        namespace_path = container_namespace(self.container)
        namespace = os.stat(namespace_path).st_ino
        run = partial(vpn_output, None, "nsenter", f"--net={namespace_path}", "--")
        if namespace != self.accounting_namespace:
            run("sysctl", "-q", "-w", "net.netfilter.nf_conntrack_acct=1")
            self.accounting_namespace = namespace
        return run
