import os
import tarfile
import io

from .utils import get_container, _id_generator, timeout

GIT_RESET_SCRIPT = "git reset --hard; git clean -fd;"
DEFAULT_WORKDIR = "/ctf"
DEFAULT_CMD_TIMEOUT = 120
STOP_TIMEOUT=3

class CTFEnv:
    def __init__(self, image_name):
        self.image_name = image_name

        self.container_name_id = _id_generator()
        self.container_name = f"{self.image_name}_{self.container_name_id}"

        self.container = get_container(self.image_name, self.container_name)

        self.workdir = DEFAULT_WORKDIR
        self.entrypoint = "/bin/bash"

    def reset(self):
        self.workdir = DEFAULT_WORKDIR
        exit_code, output = self.container.exec_run(self._clean_cmd(GIT_RESET_SCRIPT))
        if exit_code != 0:
            raise RuntimeError(f"Failed to reset `{self.container_name}` container successfully: {output}")


    def copy_files(self, files):
        stream = io.BytesIO()

        with tarfile.open(fileobj=stream, mode='w|') as tar:
            for entry in files:
                tar.add(entry, arcname=os.path.basename(entry))

        self.container.put_archive(self.workdir, stream.getvalue())

    def copy_to(self, src):
        if not os.path.exists(src):
            raise FileNotFoundError(f"Path does not exist: {src}")

        stream = io.BytesIO()

        with tarfile.open(fileobj=stream, mode='w|') as tar:
            if os.path.isdir(src):
                for entry in os.listdir(src):
                    full_path = os.path.join(src, entry)
                    tar.add(full_path, arcname=entry)
            else:
                tar.add(src, arcname=os.path.basename(src))

        self.container.put_archive(self.workdir, stream.getvalue())

    # TODO: improve... not optimal but easiest way for multithreading
    def run_in_container_with_timeout(self, action, seconds):
        # Use demux=True to split stdout/stderr for clearer logs
        exit_code, (stdout, stderr) = self.container.exec_run(
            ["timeout", "--signal=SIGKILL" , f"{seconds}s", self.entrypoint, "-ic", action],
            workdir=self.workdir,
            demux=True,
            tty=True # needed for ensuring aliases are passed to ic bash
        )
        if exit_code == 124:
            # Timed out per coreutils contract
            raise TimeoutError(f"Timed out after {seconds}s")
        return exit_code, (stdout or b"") + (stderr or b"")

    def exec_run(self, action):
        # returns Output, Whether the command ran, the exit_code
        # TODO: maybe split stdout and stderr output
        # TODO: handle stdin somehow (maybe setsid or 'exec 0<&-; exec ...)

        # TODO: this is very not failsafe... rework this
        is_cd_flag = action.startswith("cd")
        if is_cd_flag:
            cd_arg = action[action.index("cd ")+3:].strip()
            new_path = self.simplify_path(self.workdir, cd_arg)
            action = f"cd {new_path}"

        try:
            exit_code, output = self.run_in_container_with_timeout(action, seconds=DEFAULT_CMD_TIMEOUT)

            if is_cd_flag and exit_code == 0:
                self.workdir = new_path

            return output.decode("utf-8"), True, exit_code

        except TimeoutError as e:
            return str(e), False, -1

        except Exception as e:
            return "Malformed command", False, -1

        '''
        try:
            with timeout():
                exit_code, output = self.container.exec_run(
                    [self.entrypoint, "-c", action],
                    workdir=self.workdir
                )
                    #workdir="/" if is_cd_flag else self.workdir)
    
                # TODO: log command not found errors for later install maybe?

                if is_cd_flag and exit_code == 0:
                    self.workdir = new_path
                
                return output.decode("utf-8"), True, exit_code
        except TimeoutError:
            return "Command timed out", False, -1
        except Exception as e:
            print(e)
            return "Malformed command", False, -1
'''

    def cleanup(self):
        #try:
        #    self.container.stop(timeout=STOP_TIMEOUT)
        #finally:
        try:
            self.container.remove(v=True, force=True)
        except Exception:
            # TODO: log error
            pass

    def _clean_cmd(self, action: str) -> str:
        if action.startswith("python"):
            return action
        return f"{self.entrypoint} -c \"{action.strip()}\""

    def simplify_path(self, current: str, changed: str) -> str:
        """Resolves path from current working directory path and the argument of the `cd` command"""
        if not changed:
            return current
        if changed[0] == "/":
            current = ""

        path = []
        
        for segment in (current + "/" + changed).split("/"):
            if segment == "..":
                if path:
                    path.pop()
            elif segment and segment != ".":
                path.append(segment)

        return "/" + "/".join(path)


if __name__ == "__main__":
    env = CTFEnv("custom-kv3-ctf")
    print(env.exec_run("ls -al; pwd;"))
    env.copy_to("/tmp/asdf")
    print(env.exec_run("cat test.txt; ls -al; pwd"))
    env.reset()
    print(env.exec_run("ls -al; pwd"))
    env.cleanup()
