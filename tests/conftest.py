import shutil
import subprocess

import pytest

from modernizer.servers.sandbox import DOTNET_IMAGE, POSTGRES_IMAGE


@pytest.fixture(scope="session")
def sandbox_images():
    """Skip the test when Docker or one of the sandbox images is missing."""
    command = ["docker", "image", "inspect", DOTNET_IMAGE, POSTGRES_IMAGE]
    if not shutil.which("docker") or subprocess.run(command, capture_output=True).returncode != 0:
        pytest.skip("needs Docker and both sandbox images")
