from setuptools import setup

package_name = "care_emotion"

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
    tests_require=["pytest"],
    maintainer="dev-gabin",
    maintainer_email="tgb5808@gmail.com",
    description="Mobi fall response and touch reaction policies",
    license="MIT",
    entry_points={"console_scripts": [
        "fall_response = care_emotion.fall_response:main",
        "touch_emotion = care_emotion.touch_emotion:main",
    ]},
)
