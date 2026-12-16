import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

camera = runpy.run_path(str(Path(__file__).resolve().parents[1] / "camera"))


class CameraTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.usb = root / "usb"
        self.state = root / "deadline"
        self.path = self.add_device("4-2")
        self.other = self.add_device("3-9", "1234")
        context = patch.dict(camera["change"].__globals__, USB=self.usb, STATE=self.state)
        context.start()
        self.addCleanup(context.stop)

    def add_device(self, name, product="005f"):
        device = self.usb / name
        device.mkdir(parents=True)
        (device / "idVendor").write_text("30c9\n")
        (device / "idProduct").write_text(product + "\n")
        path = device / "authorized"
        path.write_text("0\n")
        return path

    def test_toggle(self):
        for expected in ("on", "off"):
            camera["change"]("toggle")
            self.assertEqual(camera["status"](), expected)
            self.assertEqual(self.other.read_text(), "0\n")

    def test_ambiguous_or_missing(self):
        duplicate = self.add_device("3-1")
        with self.assertRaises(RuntimeError):
            camera["change"]("on")
        duplicate.unlink()
        self.path.unlink()
        for path in self.usb.glob("*/idVendor"):
            path.unlink()
        with self.assertRaises(RuntimeError):
            camera["status"]()

    @patch("subprocess.run")
    @patch("time.time", return_value=1000)
    def test_timer(self, clock, run):
        camera["change"]("on", 60)
        self.assertIn("--on-calendar=@4600", run.call_args.args[0])
        camera["change"]("on", 90)
        camera["change"]("expire", 4600)
        self.assertEqual(camera["status"](), "on")
        camera["change"]("expire", 6400)
        self.assertEqual(camera["status"](), "off")
        camera["change"]("on", 60)
        camera["change"]("on")
        camera["change"]("expire", 4600)
        self.assertEqual(camera["status"](), "on")

    @patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "systemd-run"))
    def test_failed_timer_keeps_camera_off(self, run):
        with self.assertRaises(subprocess.CalledProcessError):
            camera["change"]("on", 60)
        self.assertEqual(camera["status"](), "off")


class InstallerTest(unittest.TestCase):
    def test_uninstall(self):
        # Run both halves on temporary files without real privileges or XFCE.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = Path(__file__).resolve().parents[1] / "camera-install"
            script = root / source.name
            script.write_text(source.read_text().replace("EUID", "TEST_UID")
                              .replace("/usr/local/bin/camera", str(root / "camera"))
                              .replace("/etc/udev/rules.d/", tmp + "/")
                              .replace("/run/mikistools-camera", tmp + "/state"))
            script.chmod(0o755)
            for name in ("dirname", "realpath", "rm"):
                (root / name).symlink_to("/usr/bin/" + name)

            def stub(name, body):
                path = root / name
                path.write_text('#!/usr/bin/bash\necho "${0##*/} $*" >> log\n' + body)
                path.chmod(0o755)

            stub("pkexec", 'TEST_UID=0 "$@"')
            stub("pkill", "exit 1")
            stub("udevadm", "exit 0")
            stub("camera", "exit 0")
            stub("xfconf-query", 'if [[ $* != *" -r" ]]; then echo "$SHORTCUT"; fi')
            stub("systemctl", """
case "$1 $*" in
    list-units*) printf 'run-a.timer\\nrun-b.timer\\n' ;;
    show*run-a.service) echo "{ path=$PWD/camera ; argv[]=$PWD/camera expire 123 ; }" ;;
    show*run-b.service) echo "{ path=/bin/true ; argv[]=/bin/true ; }" ;;
esac
""")
            files = [root / name for name in ("10-mikistools-camera.rules", "state",
                                             "autostart/mikistools-camera.desktop")]
            (root / "autostart").mkdir()
            for path in files:
                path.touch()
            env = dict(PATH=tmp, TEST_UID="1000", XDG_CONFIG_HOME=tmp,
                       SHORTCUT=f"{root}/camera toggle")
            subprocess.run([script, "--uninstall"], env=env, check=True)
            log = (root / "log").read_text()
            self.assertIn("camera on", log)
            self.assertIn("systemctl stop run-a.timer", log)
            self.assertNotIn("systemctl stop run-b.timer", log)
            self.assertIn(" -r\n", log)
            for path in files + [root / "camera"]:
                self.assertFalse(path.exists())
            (root / "log").write_text("")
            env["SHORTCUT"] = "other-command"
            subprocess.run([script, "--uninstall"], env=env, check=True)
            self.assertNotIn(" -r\n", (root / "log").read_text())
