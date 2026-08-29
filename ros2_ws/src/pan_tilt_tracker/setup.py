import os
from glob import glob

from setuptools import find_packages, setup

package_name = "pan_tilt_tracker"


def model_files():
    """models/ agacini kurulum dizinine oldugu gibi kopyalar."""
    entries = []
    for root, _dirs, files in os.walk("models"):
        if not files:
            continue
        entries.append(
            (
                os.path.join("share", package_name, root),
                [os.path.join(root, f) for f in files],
            )
        )
    return entries


setup(
    name=package_name,
    version="1.0.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        (os.path.join("share", package_name), ["package.xml"]),
        (os.path.join("share", package_name, "launch"), glob("launch/*.launch.py")),
        (os.path.join("share", package_name, "config"), glob("config/*.yaml")),
        (os.path.join("share", package_name, "worlds"), glob("worlds/*.sdf")),
        *model_files(),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="Yasin Bayraktar",
    maintainer_email="yasinbayraktar4@gmail.com",
    description="Pan-tilt servo + kamera ile Gazebo'da gorsel hedef takibi.",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "vision_node = pan_tilt_tracker.vision_node:main",
            "controller_node = pan_tilt_tracker.controller_node:main",
            "target_mover = pan_tilt_tracker.target_mover:main",
        ],
    },
)
