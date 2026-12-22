import json
import os
import subprocess
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

from gemma.voice.speaker import playback_device


USB = "alsa_output.usb-Seeed_Studio_ReSpeaker_XVF3800_1234-00.analog-stereo"
BLUETOOTH = "bluez_output.00_11_22_33_44_55.1"
HDMI = "alsa_output.platform-display.hdmi-stereo"


def sink(name=USB, description="ReSpeaker XVF3800 Analog Stereo", **properties):
    return dict(name=name, description=description, properties=properties)


class SpeakerSelectionTests(unittest.TestCase):
    def select(self, sinks, environ=None):
        with patch(
            "gemma.voice.speaker.subprocess.check_output",
            return_value=json.dumps(sinks),
        ) as discovery:
            selected = playback_device({} if environ is None else environ)
        discovery.assert_called_once_with(
            ["pactl", "-f", "json", "list", "sinks"], text=True, timeout=5
        )
        return selected

    def test_auto_selects_usb_output_and_conservative_stream_volume(self):
        selected = self.select(
            [
                sink(HDMI, "HDMI"),
                sink(BLUETOOTH, "WILLEN"),
                sink("alsa_output.usb-Generic-00.analog-stereo", "USB Audio"),
                sink(),
            ]
        )
        self.assertEqual(selected.name, USB)
        self.assertFalse(selected.bluetooth)
        self.assertEqual(selected.volume, 19661)
        self.assertEqual(
            selected.describe(),
            dict(name=USB, bluetooth=False, volume=19661, volume_percent=30),
        )
        with self.assertRaises(FrozenInstanceError):
            selected.name = HDMI

    def test_description_and_properties_can_identify_usb_model(self):
        profiles = [
            sink("renamed", "ReSpeaker XVF-3800", **{"device.bus": "usb"}),
            sink(
                "renamed",
                "USB Audio",
                **{"device.bus": "usb", "alsa.card_name": "ReSpeaker XVF3800"},
            ),
            sink("alsa_output.usb-ReSpeaker_3800-00.analog-stereo", "USB Audio"),
        ]
        for profile in profiles:
            with self.subTest(profile=profile):
                self.assertEqual(self.select([profile]).name, profile["name"])

    def test_explicit_wired_sink_overrides_auto_selection(self):
        selected = self.select(
            [sink(), sink(HDMI, "HDMI")], {"MOBI_SINK": HDMI}
        )
        self.assertEqual(selected.name, HDMI)
        self.assertFalse(selected.bluetooth)
        self.assertEqual(selected.volume, 19661)

    def test_bluetooth_names_keep_existing_full_stream_volume(self):
        for name in (BLUETOOTH, "bluez_sink.00_11_22_33_44_55.a2dp_sink"):
            with self.subTest(name=name):
                selected = self.select([sink(name, "WILLEN")], {"MOBI_SINK": name})
                self.assertTrue(selected.bluetooth)
                self.assertEqual(selected.volume, 65536)

    def test_bluetooth_properties_identify_renamed_output(self):
        for properties in (
            {"device.bus": "bluetooth"},
            {"device.api": "bluez5"},
            {"bluez.path": "/org/bluez/hci0/dev_00_11_22_33_44_55"},
            {"api.bluez5.address": "00:11:22:33:44:55"},
            {"device.bluetooth.protocol": "a2dp_sink"},
        ):
            with self.subTest(properties=properties):
                selected = self.select(
                    [sink("renamed", "WILLEN", **properties)],
                    {"MOBI_SINK": "renamed", "MOBI_SPEAKER_VOLUME": "25"},
                )
                self.assertTrue(selected.bluetooth)
                self.assertEqual(selected.volume, 16384)

    def test_no_default_fallback_for_missing_or_unrelated_devices(self):
        profiles = [
            [],
            [sink(HDMI, "HDMI")],
            [sink(BLUETOOTH, "WILLEN")],
            [sink("alsa_output.usb-ReSpeaker-00.analog-stereo", "ReSpeaker 4 Mic")],
            [sink("virtual", "ReSpeaker XVF3800", **{"device.bus": "pci"})],
            [sink("virtual", "ReSpeaker XVF3800", **{
                "device.bus": "usb", "device.class": "filter"
            })],
        ]
        for devices in profiles:
            with self.subTest(devices=devices), self.assertRaisesRegex(
                RuntimeError, "No USB ReSpeaker XVF3800.*MOBI_SINK"
            ):
                self.select(devices)

    def test_ambiguous_usb_outputs_require_exact_choice(self):
        other = USB.replace("1234", "5678")
        with self.assertRaisesRegex(RuntimeError, "Multiple.*MOBI_SINK") as error:
            self.select([sink(), sink(other)])
        self.assertIn(USB, str(error.exception))
        self.assertIn(other, str(error.exception))
        self.assertEqual(
            self.select([sink(), sink(other)], {"MOBI_SINK": other}).name, other
        )

    def test_incorrect_explicit_name_never_falls_back_to_usb(self):
        for name in ("ReSpeaker", USB[:-1], "@DEFAULT_SINK@"):
            with self.subTest(name=name), self.assertRaisesRegex(
                RuntimeError, "MOBI_SINK.*unavailable"
            ) as error:
                self.select([sink()], {"MOBI_SINK": name})
            self.assertIn(USB, str(error.exception))

    def test_duplicate_names_are_rejected_even_with_explicit_selection(self):
        with self.assertRaisesRegex(RuntimeError, "Duplicate.*pactl"):
            self.select([sink(), sink()], {"MOBI_SINK": USB})

    def test_volume_percent_is_bounded_and_applied_to_selected_stream(self):
        for percent, expected in (("0", 0), ("30", 19661), ("50", 32768), ("100", 65536)):
            with self.subTest(percent=percent):
                selected = self.select([sink()], {"MOBI_SPEAKER_VOLUME": percent})
                self.assertEqual(selected.volume, expected)
                self.assertEqual(selected.describe()["volume_percent"], int(percent))

    def test_invalid_volume_fails_before_discovery(self):
        for percent in ("", "-1", "101", "1.5", "30%", "loud", "NaN", 30):
            with self.subTest(percent=percent), patch(
                "gemma.voice.speaker.subprocess.check_output"
            ) as discovery, self.assertRaisesRegex(
                RuntimeError, "MOBI_SPEAKER_VOLUME.*0 to 100"
            ):
                playback_device({"MOBI_SPEAKER_VOLUME": percent})
            discovery.assert_not_called()

    def test_malformed_pactl_metadata_is_actionable(self):
        for payload in (
            "not json",
            "null",
            "{}",
            '{"sinks": []}',
            '["sink"]',
            '[{}]',
            '[{"name": ""}]',
            '[{"name": 1}]',
            '[{"name": "usb", "description": null}]',
            '[{"name": "usb", "properties": []}]',
        ):
            with self.subTest(payload=payload), patch(
                "gemma.voice.speaker.subprocess.check_output", return_value=payload
            ), self.assertRaisesRegex(RuntimeError, "pactl -f json list sinks"):
                playback_device({})

    def test_discovery_failures_explain_audio_server_dependency(self):
        for failure in (
            FileNotFoundError("pactl"),
            subprocess.CalledProcessError(1, "pactl"),
            subprocess.TimeoutExpired("pactl", 5),
        ):
            with self.subTest(failure=failure), patch(
                "gemma.voice.speaker.subprocess.check_output", side_effect=failure
            ), self.assertRaisesRegex(RuntimeError, "PulseAudio/PipeWire-Pulse"):
                playback_device({})

    @patch.dict(os.environ, {"MOBI_SINK": BLUETOOTH}, clear=True)
    def test_supplied_environment_is_not_merged_with_process_environment(self):
        self.assertEqual(self.select([sink(), sink(BLUETOOTH)]).name, USB)
        with patch(
            "gemma.voice.speaker.subprocess.check_output",
            return_value=json.dumps([sink(), sink(BLUETOOTH)]),
        ):
            self.assertEqual(playback_device().name, BLUETOOTH)


if __name__ == "__main__":
    unittest.main()
