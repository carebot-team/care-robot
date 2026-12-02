"""Existing Mobi apartment assets and the matching Gazebo-only occupancy map."""

import math
from xml.etree import ElementTree as ET

OAK = "0.65 0.44 0.25 1"
WALNUT = "0.30 0.18 0.11 1"
SAGE = "0.32 0.53 0.44 1"
CREAM = "0.91 0.83 0.68 1"
TERRACOTTA = "0.69 0.35 0.24 1"
BLUE = "0.28 0.44 0.53 1"
PLASTER = "0.94 0.92 0.87 1"
WOOD_FLOOR = "0.82 0.69 0.48 1"
ENTRY_TILE = "0.67 0.67 0.67 1"
TILE = "0.68 0.76 0.77 1"
WINDOW = "0.49 0.73 0.82 1"
WALL_HEIGHT = 1.28
WALL_WIDTH = 0.14
HALL_X = -1.25


def values(numbers):
    return " ".join(f"{number:g}" for number in numbers)


def furniture(world, name, x, y, yaw=0):
    model = ET.SubElement(world, "model", name=name)
    ET.SubElement(model, "static").text = "true"
    ET.SubElement(model, "pose").text = values((x, y, 0, 0, 0, yaw))
    return ET.SubElement(model, "link", name="body")


def box(link, name, position, size, color, solid=True):
    # Gazebo's GPU LiDAR sees visuals. Collision geometry stops the robot.
    for kind in (("visual", "collision") if solid else ("visual",)):
        part = ET.SubElement(link, kind, name=f"{name}_{kind}")
        ET.SubElement(part, "pose").text = values((*position, 0, 0, 0))
        geometry = ET.SubElement(part, "geometry")
        ET.SubElement(ET.SubElement(geometry, "box"), "size").text = values(size)
        if kind == "visual":
            material = ET.SubElement(part, "material")
            ET.SubElement(material, "ambient").text = color
            ET.SubElement(material, "diffuse").text = color


def legs(link, offset_x, offset_y, height, width, color):
    corners = ((-offset_x, -offset_y), (-offset_x, offset_y),
               (offset_x, -offset_y), (offset_x, offset_y))
    for index, (x, y) in enumerate(corners, 1):
        box(link, f"leg_{index}", (x, y, height / 2), (width, width, height), color)


def wall(link, name, start, end, offset, *, vertical=False, height=WALL_HEIGHT):
    center = (start + end) / 2
    length = end - start
    x, y = (offset, center) if vertical else (center, offset)
    width, depth = (WALL_WIDTH, length) if vertical else (length, WALL_WIDTH)
    box(link, name, (x, y, height / 2), (width, depth, height), PLASTER)


def north_window(link, name, start, end):
    wall(link, f"{name}_sill", start, end, 4.0, height=0.68)
    center = (start + end) / 2
    width = end - start
    box(link, f"{name}_glass", (center, 4.0, 0.98), (width, 0.045, 0.60), WINDOW)
    box(link, f"{name}_frame_top", (center, 4.0, 1.255), (width, 0.13, 0.05), PLASTER)
    box(link, f"{name}_frame_mid", (center, 4.0, 0.98), (0.055, 0.13, 0.60), PLASTER)


def open_room_door(world, name, north_edge, color):
    # Open toward the bedroom so the leaf sits beside the route.
    door = furniture(world, name, HALL_X - 0.53, north_edge - 0.05)
    box(door, "leaf", (0, 0, 0.62), (1.03, 0.045, 1.18), color)
    for side, y in (("inside", 0.032), ("outside", -0.032)):
        box(door, f"handle_{side}", (-0.40, y, 0.60), (0.095, 0.035, 0.035),
            WALNUT, solid=False)


def build_structure(world):
    floor = furniture(world, "apartment_floor", 0, 0)
    box(floor, "slab", (0, 0, -0.12), (10.16, 8.16, 0.24), WOOD_FLOOR)
    box(floor, "entry_tile", (-0.545, -3.10, 0.002), (1.41, 1.80, 0.004), ENTRY_TILE, solid=False)
    for index in range(1, 20):
        x = -5.0 + index * 0.50
        box(floor, f"grain_{index}", (x, 0, 0.001), (0.009, 8.0, 0.001),
            "0.74 0.60 0.41 1", solid=False)

    walls = furniture(world, "apartment_walls", 0, 0)
    wall(walls, "outer_west", -4.0, 4.0, -5.0, vertical=True)
    wall(walls, "outer_east", -4.0, 4.0, 5.0, vertical=True)
    wall(walls, "outer_south", -5.0, 5.0, -4.0)
    wall(walls, "outer_north_left", -5.0, -4.5, 4.0)
    wall(walls, "outer_north_mid", -2.35, 1.55, 4.0)
    wall(walls, "outer_north_right", 4.35, 5.0, 4.0)
    north_window(walls, "bedroom_window", -4.5, -2.35)
    north_window(walls, "living_window", 1.55, 4.35)

    wall(walls, "bedroom_divider", -5.0, HALL_X, 1.15)
    # The gaps at the hallway are the two 1.04 m bedroom doorways.
    for index, (start, end) in enumerate(((-4.0, -0.77), (0.27, 1.78), (2.82, 4.0)), 1):
        wall(walls, f"hall_wall_{index}", start, end, HALL_X, vertical=True)
    wall(walls, "entry_kitchen_divider", -4.0, -2.18, 0.16, vertical=True)
    box(walls, "front_door", (-0.545, -3.921, 0.64), (1.04, 0.02, 1.24), OAK, solid=False)
    open_room_door(world, "north_bedroom_door", 2.82, OAK)
    open_room_door(world, "south_bedroom_door", 0.27, OAK)


def furnish_bedroom(world, name, y, cabinet_y, accent):
    bed = furniture(world, f"{name}_bed", -3.92, y)
    box(bed, "frame", (0, 0, 0.17), (1.58, 2.08, 0.28), WALNUT)
    box(bed, "mattress", (0, 0, 0.41), (1.52, 2.0, 0.20), CREAM)
    box(bed, "headboard", (0, 1.00, 0.47), (1.62, 0.10, 0.84), OAK)
    box(bed, "cover", (0, -0.32, 0.53), (1.53, 1.30, 0.055), accent)
    for index, x in enumerate((-0.36, 0.36), 1):
        box(bed, f"pillow_{index}", (x, 0.67, 0.55), (0.54, 0.34, 0.09), PLASTER)

    wardrobe = furniture(world, f"{name}_wardrobe", -2.30, cabinet_y)
    box(wardrobe, "case", (0, 0, 0.59), (0.92, 0.48, 1.18), OAK)
    for index, x in enumerate((-0.23, 0.23), 1):
        box(wardrobe, f"panel_{index}", (x, -0.25, 0.59), (0.43, 0.035, 1.10), CREAM)


def furnish_kitchen(world):
    kitchen = furniture(world, "kitchen_cabinets", 3.12, -3.55)
    box(kitchen, "base", (0, 0, 0.41), (3.2, 0.64, 0.82), CREAM)
    box(kitchen, "worktop", (0, 0, 0.85), (3.26, 0.69, 0.065), WALNUT)
    for index, x in enumerate((-1.18, -0.39, 0.39, 1.18), 1):
        box(kitchen, f"door_{index}", (x, 0.33, 0.40), (0.75, 0.03, 0.65), OAK)
    box(kitchen, "sink", (-0.63, 0.02, 0.89), (0.63, 0.42, 0.024), TILE)
    box(kitchen, "tap", (-0.63, -0.22, 0.98), (0.035, 0.04, 0.18), TILE)
    box(kitchen, "cooktop", (0.91, 0.02, 0.89), (0.59, 0.42, 0.028), "0.12 0.14 0.16 1")

    fridge = furniture(world, "kitchen_fridge", 4.53, -2.68)
    box(fridge, "case", (0, 0, 0.62), (0.69, 0.67, 1.24), PLASTER)
    box(fridge, "handle", (-0.36, -0.20, 0.77), (0.045, 0.04, 0.31), TILE)


def furnish_house(world):
    furnish_bedroom(world, "north_bedroom", 2.59, 3.61, SAGE)
    furnish_bedroom(world, "south_bedroom", -0.48, 0.82, BLUE)
    furnish_kitchen(world)

    rug = furniture(world, "mobi_living_rug", 2.93, 2.60)
    box(rug, "edge", (0, 0, 0.006), (2.82, 1.72, 0.008), BLUE, solid=False)
    box(rug, "weave", (0, 0, 0.011), (2.64, 1.54, 0.004), CREAM, solid=False)
    for index, y in enumerate((-0.66, 0.66), 1):
        box(rug, f"stripe_{index}", (0, y, 0.014), (2.52, 0.07, 0.002), BLUE, solid=False)

    sofa = furniture(world, "mobi_living_sofa", 2.93, 3.40)
    box(sofa, "base", (0, 0, 0.19), (2.44, 0.82, 0.30), SAGE)
    box(sofa, "back", (0, 0.32, 0.56), (2.44, 0.19, 0.49), SAGE)
    for side, x in (("left", -1.12), ("right", 1.12)):
        box(sofa, f"{side}_arm", (x, -0.04, 0.46), (0.20, 0.74, 0.25), SAGE)
    for index, x in enumerate((-0.68, 0.0, 0.68), 1):
        box(sofa, f"seat_{index}", (x, -0.09, 0.385), (0.65, 0.60, 0.10), SAGE)
    box(sofa, "cream_cushion", (-0.77, 0.13, 0.57), (0.34, 0.16, 0.26), CREAM)
    box(sofa, "clay_cushion", (0.80, 0.13, 0.56), (0.31, 0.17, 0.24), TERRACOTTA)

    coffee = furniture(world, "mobi_coffee_table", 2.93, 2.24)
    legs(coffee, 0.46, 0.21, 0.34, 0.09, WALNUT)
    box(coffee, "top", (0, 0, 0.37), (1.18, 0.60, 0.06), OAK)
    box(coffee, "book", (0.20, 0.02, 0.42), (0.29, 0.18, 0.04), BLUE)

    tv = furniture(world, "living_room_tv_and_console", 2.93, 1.16)
    box(tv, "console", (0, 0, 0.24), (1.62, 0.36, 0.40), WALNUT)
    box(tv, "console_top", (0, 0, 0.455), (1.66, 0.39, 0.035), OAK)
    for index, x in enumerate((-0.49, 0.0, 0.49), 1):
        box(tv, f"drawer_{index}", (x, 0.18, 0.24), (0.46, 0.022, 0.21), OAK)
    for index, x in enumerate((-0.44, 0.44), 1):
        box(tv, f"tv_foot_{index}", (x, 0, 0.51), (0.10, 0.16, 0.075), WALNUT)
    box(tv, "tv_case", (0, 0, 0.86), (1.22, 0.075, 0.65), "0.11 0.12 0.13 1")
    box(tv, "tv_screen", (0, 0.041, 0.86), (1.16, 0.009, 0.58),
        "0.16 0.22 0.27 1", solid=False)

    cabinet = furniture(world, "mobi_wall_cabinet", 4.64, 1.75, -1.570796)
    box(cabinet, "body", (0, 0, 0.39), (1.38, 0.45, 0.76), WALNUT)
    box(cabinet, "top", (0, 0, 0.79), (1.46, 0.49, 0.04), OAK)
    for side, x in (("left", -0.34), ("right", 0.34)):
        box(cabinet, f"{side}_door", (x, 0.23, 0.39), (0.65, 0.04, 0.66), OAK)
    box(cabinet, "planter", (-0.43, 0, 0.92), (0.22, 0.22, 0.22), TERRACOTTA)
    box(cabinet, "leaves", (-0.43, 0, 1.12), (0.27, 0.24, 0.24), SAGE)

    table_x, table_y = 2.94, -1.0
    table = furniture(world, "mobi_dining_table", table_x, table_y, -1.570796)
    legs(table, 0.59, 0.32, 0.72, 0.09, WALNUT)
    box(table, "top", (0, 0, 0.75), (1.53, 0.94, 0.06), OAK)
    box(table, "runner", (0, 0, 0.784), (1.16, 0.26, 0.007), CREAM, solid=False)

    for side, offset_x, yaw in (("east", 0.68, -1.570796), ("west", -0.68, 1.570796)):
        for row, offset_y in (("north", 0.38), ("south", -0.38)):
            chair = furniture(world, f"mobi_chair_{side}_{row}",
                              table_x + offset_x, table_y + offset_y, yaw)
            legs(chair, 0.17, 0.17, 0.41, 0.065, WALNUT)
            box(chair, "seat", (0, 0, 0.43), (0.44, 0.44, 0.06), SAGE)
            box(chair, "back", (0, 0.19, 0.63), (0.43, 0.08, 0.40), OAK)


def configure_gui(world):
    gui = ET.SubElement(world, "gui", fullscreen="0")
    view = ET.SubElement(gui, "plugin", filename="MinimalScene", name="3D View")
    view_ui = ET.SubElement(view, "gz-gui")
    ET.SubElement(view_ui, "property", type="string", key="state").text = "docked"
    ET.SubElement(view_ui, "property", type="bool", key="showTitleBar").text = "false"
    ET.SubElement(view, "engine").text = "ogre2"
    ET.SubElement(view, "camera_pose").text = "0 -8.2 14.2 0 1.0472 1.5708"
    ET.SubElement(view, "ambient_light").text = "0.80 0.80 0.78"
    ET.SubElement(view, "background_color").text = "0.80 0.88 0.92"

    for filename in ("GzSceneManager", "InteractiveViewControl"):
        plugin = ET.SubElement(gui, "plugin", filename=filename, name=filename)
        plugin_ui = ET.SubElement(plugin, "gz-gui")
        ET.SubElement(plugin_ui, "property", type="double", key="width").text = "5"
        ET.SubElement(plugin_ui, "property", type="double", key="height").text = "5"
        ET.SubElement(plugin_ui, "property", type="string", key="state").text = "floating"
        ET.SubElement(plugin_ui, "property", type="bool", key="showTitleBar").text = "false"

    controls = ET.SubElement(gui, "plugin", filename="WorldControl", name="World Control")
    ET.SubElement(controls, "play_pause").text = "true"
    ET.SubElement(controls, "step").text = "true"
    ET.SubElement(controls, "start_paused").text = "false"
    ET.SubElement(controls, "use_event").text = "true"


def add_fall_scene(world):
    person = furniture(world, "mobi_demo_person", 1.24, -1.45)
    skin = "0.76 0.55 0.40 1"
    for side, x in (("left", -0.10), ("right", 0.10)):
        box(person, f"{side}_leg", (x, 0, 0.405), (0.14, 0.20, 0.71), BLUE)
        box(person, f"{side}_shoe", (x, 0.046, 0.065), (0.145, 0.25, 0.13), WALNUT)
    for side, x in (("left", -0.23), ("right", 0.23)):
        box(person, f"{side}_arm", (x, 0.015, 1.012), (0.10, 0.15, 0.51), TERRACOTTA)
        box(person, f"{side}_hand", (x, 0.015, 0.72), (0.092, 0.12, 0.13), skin)
    box(person, "torso", (0, 0, 1.04), (0.37, 0.26, 0.57), TERRACOTTA)
    box(person, "head", (0, 0, 1.48), (0.225, 0.22, 0.26), skin)
    box(person, "hair", (0, -0.024, 1.61), (0.23, 0.215, 0.075), WALNUT)

    obstacle = furniture(world, "mobi_demo_carton", 1.42, 1.15)
    box(obstacle, "carton", (0, 0, 0.23), (0.32, 0.32, 0.46), OAK)
    box(obstacle, "tape", (0, 0, 0.462), (0.32, 0.035, 0.004), CREAM, solid=False)


def apartment_world(fall_demo=False):
    sdf = ET.Element("sdf", version="1.8")
    world = ET.SubElement(sdf, "world", name="default")
    physics = ET.SubElement(world, "physics", name="apartment_physics", type="ode")
    ET.SubElement(physics, "max_step_size").text = "0.001"
    ET.SubElement(physics, "real_time_factor").text = "1"
    ET.SubElement(physics, "real_time_update_rate").text = "1000"
    for library, system in (("physics", "Physics"), ("user-commands", "UserCommands"),
                            ("scene-broadcaster", "SceneBroadcaster"), ("imu", "Imu"),
                            ("sensors", "Sensors")):
        plugin = ET.SubElement(world, "plugin", filename=f"gz-sim-{library}-system",
                               name=f"gz::sim::systems::{system}")
        if system == "Sensors":
            ET.SubElement(plugin, "render_engine").text = "ogre2"

    # Ambient lighting avoids the GUI's directional-light creation path.
    scene = ET.SubElement(world, "scene")
    ET.SubElement(scene, "ambient").text = "0.80 0.80 0.78 1"
    configure_gui(world)
    build_structure(world)
    furnish_house(world)
    if fall_demo:
        add_fall_scene(world)
    return ET.ElementTree(sdf)

MAP_RESOLUTION = 0.05
MAP_ORIGIN = (-5.20, -4.20)
MAP_SIZE = (208, 168)
SPAWN = (1.24, 2.61, -math.pi / 2)
PERSON = (1.24, -1.45)


def occupied_cells(world):
    origin_x, origin_y = MAP_ORIGIN
    width, height = MAP_SIZE
    resolution = MAP_RESOLUTION
    cells = bytearray(width * height)
    for row in range(height):
        y = origin_y + (row + 0.5) * resolution
        for col in range(width):
            x = origin_x + (col + 0.5) * resolution
            cells[row * width + col] = 254 if abs(x) < 5 and abs(y) < 4 else 0

    for model in world.findall("world/model"):
        if model.get("name") == "mobi_demo_person":
            # The person moves; Nav2 observes them through the live scan.
            continue
        x0, y0, z0, _, _, yaw = map(float, model.findtext("pose").split())
        c, s = math.cos(yaw), math.sin(yaw)
        for collision in model.findall("link/collision"):
            dx, dy, dz, _, _, _ = map(float, collision.findtext("pose").split())
            w, h, depth = map(float, collision.findtext("geometry/box/size").split())
            if z0 + dz + depth / 2 <= 0.015 or z0 + dz - depth / 2 > 0.25:
                continue
            x = x0 + c * dx - s * dy
            y = y0 + s * dx + c * dy
            pad = resolution / 2
            rx, ry = w / 2 + pad, h / 2 + pad
            bound_x, bound_y = abs(c) * rx + abs(s) * ry, abs(s) * rx + abs(c) * ry
            first_col = max(0, math.floor((x - bound_x - origin_x) / resolution))
            last_col = min(width, math.ceil((x + bound_x - origin_x) / resolution))
            first_row = max(0, math.floor((y - bound_y - origin_y) / resolution))
            last_row = min(height, math.ceil((y + bound_y - origin_y) / resolution))
            for row in range(first_row, last_row):
                sy = origin_y + (row + 0.5) * resolution - y
                for col in range(first_col, last_col):
                    sx = origin_x + (col + 0.5) * resolution - x
                    if abs(c * sx + s * sy) <= rx and abs(-s * sx + c * sy) <= ry:
                        cells[row * width + col] = 0
    return cells


def write_map(world, directory):
    width, height = MAP_SIZE
    cells = occupied_cells(world)
    image = directory / "mobi_house.pgm"
    with image.open("wb") as output:
        output.write(f"P5\n{width} {height}\n255\n".encode("ascii"))
        for row in reversed(range(height)):
            output.write(cells[row * width : (row + 1) * width])
    metadata = directory / "mobi_house.yaml"
    metadata.write_text(
        f"image: {image.name}\nmode: trinary\nresolution: {MAP_RESOLUTION}\n"
        f"origin: [{MAP_ORIGIN[0]}, {MAP_ORIGIN[1]}, 0.0]\n"
        "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n",
        encoding="utf-8",
    )
    return metadata


def write_world(directory, blocked):
    world = apartment_world(fall_demo=True)
    if blocked:
        barrier = furniture(world.find("world"), "mobi_blocked_test_wall", 0, 0)
        box(barrier, "barrier", (0, 0, 0.36), (10.0, 0.18, 0.72), TERRACOTTA)
    world_path = directory / "mobi_house.world"
    world.write(world_path, encoding="utf-8", xml_declaration=True)
    return world_path, write_map(world, directory)


def write_rviz(directory):
    configuration = directory / "mobi_fall.rviz"
    configuration.write_text("""Panels:
  - Class: rviz_common/Displays
    Name: Displays
Visualization Manager:
  Class: ''
  Displays:
    - Class: rviz_default_plugins/Map
      Name: Nav2 Map
      Enabled: true
      Topic:
        Value: /map
        Durability Policy: Transient Local
    - Class: rviz_default_plugins/Grid
      Name: Floor Grid
      Cell Size: 1
      Plane Cell Count: 12
      Alpha: 0.24
      Enabled: true
    - Class: rviz_default_plugins/LaserScan
      Name: LiDAR Returns
      Enabled: true
      Topic:
        Value: /scan
        Reliability Policy: Best Effort
      Color Transformer: FlatColor
      Color: 51; 239; 218
      Style: Points
      Size (Pixels): 5
      Decay Time: 0
    - Class: rviz_default_plugins/Odometry
      Name: Waffle Direction
      Enabled: true
      Topic:
        Value: /odom
        Reliability Policy: Best Effort
      Shape: Arrow
      Color: 255; 208; 54
      Keep: 1
      Shaft Length: 0.31
      Head Length: 0.13
    - Class: rviz_default_plugins/Image
      Name: Waffle Camera
      Enabled: true
      Topic:
        Value: /camera/image_raw
        Reliability Policy: Best Effort
      Transport Hint: raw
  Enabled: true
  Global Options:
    Background Color: 24; 29; 35
    Fixed Frame: map
  Name: root
  Tools:
    - Class: rviz_default_plugins/MoveCamera
  Views:
    Current:
      Class: rviz_default_plugins/TopDownOrtho
      Name: Current View
      Angle: 1.570796
      Scale: 76
      X: 0
      Y: 0
Window Geometry:
  Width: 760
  Height: 680
""", encoding="utf-8")
    return configuration


def write_waffle(tb3, directory):
    waffle = ET.parse(tb3 / "models" / "turtlebot3_waffle" / "model.sdf")
    base = waffle.find("./model/link[@name='base_link']")
    if base is None:
        raise RuntimeError("Waffle base_link을 찾을 수 없습니다.")
    box(base, "mobi_demo_led", (-0.105, 0, 0.29), (0.18, 0.18, 0.075),
        "0.13 0.13 0.13 1", solid=False)
    camera_link = waffle.find("./model/link[@name='camera_rgb_frame']")
    camera = camera_link.find("sensor[@type='camera']") if camera_link is not None else None
    camera_mount = None
    if camera is not None:
        # Move the demo sensor without changing the robot's physical geometry.
        mount_z = float(camera_link.findtext("pose", default="0 0 0 0 0 0").split()[2])
        rise = f"{0.70 - mount_z:g}"
        pitch = "0.1570796"  # Positive pitch tilts Gazebo's +X camera axis down by 9°.
        pose = camera.find("pose")
        if pose is None:
            pose = ET.SubElement(camera, "pose")
        pose.attrib.pop("relative_to", None)
        pose.text = f"0 0 {rise} 0 {pitch} 0"
        frame_id = camera.find("gz_frame_id")
        if frame_id is None:
            frame_id = ET.SubElement(camera, "gz_frame_id")
        frame_id.text = "mobi_demo_camera_frame"
        camera_mount = (rise, pitch, frame_id.text)
        # A smaller demo preview keeps the Gazebo and RViz windows responsive.
        camera.find("update_rate").text = "12"
        camera.find("camera/horizontal_fov").text = "1.20"
        camera.find("camera/image/width").text = "640"
        camera.find("camera/image/height").text = "480"
    model_path = directory / "waffle_demo.sdf"
    waffle.write(model_path, encoding="utf-8", xml_declaration=True)
    return model_path, camera_mount
