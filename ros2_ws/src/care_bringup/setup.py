from glob import glob

from setuptools import setup

package_name = "care_bringup"

setup(
    name=package_name,
    version="0.1.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.launch.py")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="dev-gabin",
    maintainer_email="tgb5808@gmail.com",
    description="Fall response launch profiles for Gazebo and Orin",
    license="MIT",
    entry_points={"console_scripts": [
        "gazebo_map_tf = care_bringup.gazebo_map_tf:main",
    ]},
)
