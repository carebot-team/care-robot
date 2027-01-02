from setuptools import setup

package_name = "care_interaction"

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
    description="Mobi conversation (Whisper, Gemma, Supertonic) and fall check-in",
    license="MIT",
    entry_points={"console_scripts": [
        "fall_check_in = care_interaction.fall_check_in:main",
        "conversation = care_interaction.conversation:main",
    ]},
)
