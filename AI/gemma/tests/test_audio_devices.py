import os
import re
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

from gemma.voice.devices import CaptureDevice, capture_device


def profile(channels=6, rates="16000", altset=1, sample_format="S32_LE"):
    return (
        f"  Interface 2\n"
        f"    Altset {altset}\n"
        f"    Format: {sample_format}\n"
        f"    Channels: {channels}\n"
        f"    Endpoint: 0x82 (2 IN) (ASYNC)\n"
        f"    Rates: {rates}\n"
        f"    Bits: 32\n"
    )


class CaptureDeviceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(
        self,
        name="Seeed ReSpeaker XVF3800 at usb-1-2, high speed : USB Audio",
        *,
        card=2,
        stream=0,
        body=None,
    ):
        path = self.root / f"card{card}" / f"stream{stream}"
        path.parent.mkdir(exist_ok=True)
        if body is None:
            body = "Capture:\n  Status: Stop\n" + profile()
        path.write_text(name + "\n\n" + body, encoding="utf-8")
        return path

    def device(self, **environ):
        return capture_device(self.root, environ=environ)

    def test_six_usb_channels_and_default_asr_channel(self):
        self.write()
        device = self.device()
        self.assertIsInstance(device, CaptureDevice)
        self.assertEqual(
            (
                device.alsa,
                device.rate,
                device.channels,
                device.channel,
                device.respeaker,
            ),
            ("plughw:2,0", 16000, 6, 1, True),
        )
        self.assertEqual(device.describe()["channels"], 6)
        self.assertEqual(device.describe()["channel"], 1)
        with self.assertRaises(FrozenInstanceError):
            device.channel = 0

    def test_conference_and_other_explicit_output_channels(self):
        self.write()
        for channel in (0, 1, 5):
            with self.subTest(channel=channel):
                device = self.device(MOBI_MIC_CHANNEL=str(channel))
                self.assertEqual(device.channel, channel)
                self.assertEqual(device.channels, 6)

    def test_stereo_firmware_uses_its_native_rate(self):
        for rate in (16000, 48000):
            with self.subTest(rate=rate):
                self.write(body="Capture:\n" + profile(2, str(rate)))
                device = self.device()
                self.assertEqual(
                    (device.rate, device.channels, device.channel), (rate, 2, 1)
                )

    def test_only_capture_section_controls_the_profile(self):
        self.write(
            body="Playback:\n"
            + profile(6, "16000")
            + "\nCapture:\n"
            + profile(2, "48000")
        )
        device = self.device()
        self.assertEqual((device.rate, device.channels), (48000, 2))
        with self.assertRaisesRegex(ValueError, "advertised"):
            self.device(MOBI_MIC_RATE="16000")

    def test_playback_after_capture_is_ignored(self):
        self.write(
            body="Capture:\n"
            + profile()
            + "\nPlayback:\n"
            + profile(2, "48000")
        )
        self.assertEqual((self.device().rate, self.device().channels), (16000, 6))
        with self.assertRaisesRegex(ValueError, "advertised"):
            self.device(MOBI_MIC_RATE="48000")

    def test_altsets_keep_channels_with_their_advertised_rates(self):
        self.write(
            body="Capture:\n"
            + profile(2, "48000", altset=1)
            + profile(6, "16000", altset=2)
        )
        preferred = self.device()
        overridden = self.device(MOBI_MIC_RATE="48000")
        self.assertEqual((preferred.rate, preferred.channels), (16000, 6))
        self.assertEqual((overridden.rate, overridden.channels), (48000, 2))

    def test_same_profile_in_several_sample_formats_is_not_ambiguous(self):
        self.write(
            body="Capture:\n"
            + profile(6, "16000", altset=1, sample_format="S16_LE")
            + profile(6, "16000", altset=2, sample_format="S32_LE")
        )
        self.assertEqual((self.device().rate, self.device().channels), (16000, 6))

    def test_split_rate_lines_and_rate_preference(self):
        for rates in (
            "48000, 16000",
            "48000,\n      16000",
            "\n      48000,\n      16000",
        ):
            with self.subTest(rates=rates):
                self.write(body="Capture:\n" + profile(2, rates))
                self.assertEqual(self.device().rate, 16000)
                self.assertEqual(self.device(MOBI_MIC_RATE="48000").rate, 48000)

    def test_continuous_rate_range_supports_advertised_target_rates(self):
        self.write(
            "USB PnP Sound Device",
            body="Capture:\n" + profile(1, "8000 - 48000 (continuous)"),
        )
        self.assertEqual((self.device().rate, self.device().channels), (16000, 1))
        self.assertEqual(self.device(MOBI_MIC_RATE="48000").rate, 48000)

    def test_representative_running_status_does_not_define_an_altset(self):
        self.write(
            body="Capture:\n"
            "  Status: Running\n"
            "    Interface = 2\n"
            "    Altset = 1\n"
            "    Packet Size = 384\n"
            "    Momentary freq = 16000 Hz\n"
            + profile()
        )
        self.assertEqual((self.device().rate, self.device().channels), (16000, 6))

    def test_native_four_channel_layout_is_not_inferred_from_four_mics(self):
        self.write(body="Capture:\n" + profile(4, "16000"))
        with self.assertRaisesRegex(
            RuntimeError, "Unsupported ReSpeaker.*16000 Hz/4 ch"
        ):
            self.device()

    def test_unsupported_six_channel_48khz_profile_fails(self):
        self.write(body="Capture:\n" + profile(6, "48000"))
        with self.assertRaisesRegex(RuntimeError, "Unsupported ReSpeaker"):
            self.device()

    def test_unsupported_preferred_profile_requires_explicit_supported_rate(self):
        self.write(
            body="Capture:\n" + profile(4, "16000") + profile(2, "48000", altset=2)
        )
        with self.assertRaisesRegex(RuntimeError, "Unsupported ReSpeaker"):
            self.device()
        self.assertEqual(self.device(MOBI_MIC_RATE="48000").channels, 2)

    def test_different_native_channel_counts_at_one_rate_are_ambiguous(self):
        self.write(
            body="Capture:\n" + profile(2, "16000") + profile(6, "16000", altset=2)
        )
        with self.assertRaisesRegex(RuntimeError, "Ambiguous.*channel counts"):
            self.device()

    def test_missing_capture_fields_never_borrow_from_playback_or_other_altsets(self):
        for body in (
            "Playback:\n" + profile() + "Capture:\n    Channels: 6\n",
            "Capture:\n  Altset 1\n    Channels: 6\n"
            "  Altset 2\n    Rates: 16000\n",
            "Capture:\n  Status: Stop\n",
        ):
            with self.subTest(body=body):
                self.write(body=body)
                with self.assertRaisesRegex(RuntimeError, "native Capture profile"):
                    self.device()

    def test_malformed_capture_metadata_fails_with_descriptor_path(self):
        for channels, rates in (("0", "16000"), ("four", "16000"), ("6", "unknown")):
            with self.subTest(channels=channels, rates=rates):
                path = self.write(body="Capture:\n" + profile(channels, rates))
                with self.assertRaisesRegex(RuntimeError, re.escape(str(path))):
                    self.device()

    def test_unknown_native_rate_is_not_replaced_with_an_assumed_rate(self):
        self.write(body="Capture:\n" + profile(2, "44100"))
        with self.assertRaisesRegex(ValueError, "44100 Hz/2 ch"):
            self.device()

    def test_respeaker_wins_over_legacy_microphone(self):
        self.write("USB PnP Sound Device", card=1, body="Capture:\n" + profile(1))
        self.write(card=3)
        self.assertEqual(self.device().alsa, "plughw:3,0")

    def test_legacy_usb_pnp_fallback_retains_native_mono_profile(self):
        self.write("USB PnP Sound Device", body="Capture:\n" + profile(1, "48000"))
        device = self.device()
        self.assertEqual((device.rate, device.channels, device.channel), (48000, 1, 0))
        self.assertFalse(device.respeaker)

    def test_explicit_case_insensitive_name_wins_over_respeaker(self):
        self.write()
        self.write(
            "USB PnP Sound Device at usb-1-3",
            card=5,
            body="Capture:\n" + profile(1),
        )
        device = self.device(MOBI_MIC_NAME="  USB pNp  ")
        self.assertEqual(
            (device.alsa, device.channels, device.channel), ("plughw:5,0", 1, 0)
        )

    def test_unknown_generic_device_requires_explicit_name(self):
        self.write("Studio USB Audio", body="Capture:\n" + profile(2, "16000, 48000"))
        with self.assertRaisesRegex(RuntimeError, "MOBI_MIC_NAME"):
            self.device()
        device = self.device(MOBI_MIC_NAME="studio")
        self.assertEqual((device.rate, device.channels, device.channel), (16000, 2, 0))
        self.assertFalse(device.respeaker)

    def test_respeaker_3800_name_variant(self):
        self.write("ReSpeaker 3800")
        self.assertTrue(self.device().respeaker)
        self.assertEqual(self.device().channel, 1)

    def test_stream_number_selects_the_matching_alsa_pcm_device(self):
        self.write(card=12, stream=3)
        self.assertEqual(self.device().alsa, "plughw:12,3")

    def test_duplicate_respeakers_fail_instead_of_falling_back(self):
        self.write("ReSpeaker XVF3800 at usb-1-2", card=1)
        self.write("ReSpeaker XVF3800 at usb-1-3", card=2)
        self.write("USB PnP Sound Device", card=3, body="Capture:\n" + profile(1))
        with self.assertRaisesRegex(RuntimeError, "Multiple.*plughw:1,0.*plughw:2,0"):
            self.device()
        self.assertEqual(self.device(MOBI_MIC_NAME="usb-1-3").alsa, "plughw:2,0")

    def test_duplicate_legacy_and_explicit_matches_fail(self):
        self.write("USB PnP Sound Device at usb-1-2", card=1)
        self.write("USB PnP Sound Device at usb-1-3", card=2)
        for environ in ({}, {"MOBI_MIC_NAME": "USB PnP"}):
            with self.subTest(environ=environ):
                with self.assertRaisesRegex(RuntimeError, "Multiple.*MOBI_MIC_NAME"):
                    self.device(**environ)

    def test_explicit_missing_name_does_not_fall_back(self):
        self.write()
        with self.assertRaisesRegex(RuntimeError, "MOBI_MIC_NAME='not connected'"):
            self.device(MOBI_MIC_NAME="not connected")

    def test_playback_only_devices_are_not_microphones(self):
        self.write(body="Playback:\n" + profile(2, "48000"))
        with self.assertRaisesRegex(RuntimeError, "No USB Capture"):
            self.device()

    def test_unplugged_and_missing_proc_tree_report_connection_error(self):
        with self.assertRaisesRegex(RuntimeError, "Connect the microphone"):
            self.device()
        path = self.write()
        path.unlink()
        with self.assertRaisesRegex(RuntimeError, "Connect the microphone"):
            self.device()
        with self.assertRaisesRegex(RuntimeError, "Connect the microphone"):
            capture_device(self.root / "missing", environ={})

    def test_disappearing_descriptor_is_treated_as_unplugged(self):
        self.write()
        with patch.object(Path, "read_text", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RuntimeError, "No USB Capture"):
                self.device()

    def test_unreadable_descriptor_fails_clearly(self):
        self.write()
        with patch.object(Path, "read_text", side_effect=PermissionError("denied")):
            with self.assertRaisesRegex(RuntimeError, "permissions"):
                self.device()

    def test_invalid_rate_and_channel_overrides_fail(self):
        self.write()
        for value in ("", "16000.0", "not a rate", "0", "-1", "44100", "48000"):
            with self.subTest(rate=value):
                with self.assertRaisesRegex(ValueError, "MOBI_MIC_RATE"):
                    self.device(MOBI_MIC_RATE=value)
        for value in ("", "1.0", "ASR", "-1", "6"):
            with self.subTest(channel=value):
                with self.assertRaisesRegex(ValueError, "MOBI_MIC_CHANNEL"):
                    self.device(MOBI_MIC_CHANNEL=value)

    def test_channel_override_is_validated_against_selected_rate_profile(self):
        self.write(
            body="Capture:\n" + profile(6, "16000") + profile(2, "48000", altset=2)
        )
        self.assertEqual(self.device(MOBI_MIC_CHANNEL="5").channel, 5)
        with self.assertRaisesRegex(ValueError, "0 to 1"):
            self.device(MOBI_MIC_RATE="48000", MOBI_MIC_CHANNEL="5")

    def test_default_environment_is_read_without_mutation(self):
        self.write()
        with patch.dict(os.environ, {"MOBI_MIC_CHANNEL": "0"}, clear=True):
            self.assertEqual(capture_device(self.root).channel, 0)
            self.assertEqual(dict(os.environ), {"MOBI_MIC_CHANNEL": "0"})
            self.assertEqual(capture_device(self.root, environ={}).channel, 1)


if __name__ == "__main__":
    unittest.main()
