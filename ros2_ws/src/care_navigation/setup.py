from setuptools import setup

package_name = "care_navigation"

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
    description="Person approach using the Nav2 action server",
    license="MIT",
    entry_points={"console_scripts": [
        "person_approach = care_navigation.person_approach:main",
        "sound_turn = care_navigation.sound_turn:main",
    ]},
)
