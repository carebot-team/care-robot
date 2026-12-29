from setuptools import setup

package_name = "care_perception"

setup(
    name=package_name,
    version="0.1.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="dev-gabin",
    maintainer_email="tgb5808@gmail.com",
    description="D435 fall detection adapter and Gazebo fall stimulus",
    license="MIT",
    entry_points={"console_scripts": [
        "realsense_fall = care_perception.realsense_fall:main",
        "lying_photos = care_perception.lying_check:main",
        "gazebo_fall = care_perception.gazebo_fall:main",
        "people_tracker = care_perception.people_tracker:main",
    ]},
)
