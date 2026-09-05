"""spatial: doastra's research package for ACT/Diffusion spatial generalisation.

Package marker only - importing this module has NO side effects: it must not
import torch/mujoco/lerobot, create files, or touch the read-only source tree.
Heavy imports belong inside the modules that need them, after
``spatial.isolation.assert_runtime_isolated()`` has passed.
"""

__version__ = "0.1.0"
