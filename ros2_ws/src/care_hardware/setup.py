from setuptools import setup

package_name = "care_hardware"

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
    description="Mobi hardware adapters: Gazebo LED, MCU serial bridge, neck and arm servos (mock until parts arrive)",
    license="MIT",
    entry_points={"console_scripts": [
        "gazebo_led = care_hardware.gazebo_led:main",
        "serial_bridge = care_hardware.serial_bridge:main",
        "fake_mcu = care_hardware.fake_mcu:main",
        "serial_loop_check = care_hardware.serial_loop_check:main",
        "servo_node = care_hardware.servo_node:main",
    ]},
)
