# -*- coding: utf-8 -*-
#
# Copyright (c) 2026 Softcatala
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation; either
# version 2.1 of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public
# License along with this program; if not, write to the
# Free Software Foundation, Inc., 59 Temple Place - Suite 330,
# Boston, MA 02111-1307, USA.

import gzip
import io
import os
import stat
import tarfile
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from builder.compressedfileset import CompressedFileSet
from builder.crawlerfileset import CrawlFileSet


class TestCompressedFileSet(unittest.TestCase):
    def _create_zip(self, zip_path, entries):
        with zipfile.ZipFile(zip_path, "w") as zf:
            for name, content in entries:
                zf.writestr(name, content)

    def _create_tar(self, tar_path, mode, entries):
        with tarfile.open(tar_path, mode) as tf:
            for name, content in entries:
                data = content.encode("utf-8")
                info = tarfile.TarInfo(name=name)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))

    def test_uncompress_zip(self):
        with tempfile.TemporaryDirectory() as base_dir:
            archive = os.path.join(base_dir, "ca.zip")
            dest_dir = os.path.join(base_dir, "out")
            os.makedirs(dest_dir)
            self._create_zip(
                archive,
                [("ca.po", "root"), ("nested/", ""), ("nested/app.po", "nested")],
            )

            CompressedFileSet.uncompress(archive, True, dest_dir)

            with open(os.path.join(dest_dir, "ca.po"), "r") as f:
                self.assertEqual("root", f.read())
            with open(os.path.join(dest_dir, "nested", "app.po"), "r") as f:
                self.assertEqual("nested", f.read())

    def test_uncompress_tar_gz(self):
        with tempfile.TemporaryDirectory() as base_dir:
            archive = os.path.join(base_dir, "ca.tar.gz")
            dest_dir = os.path.join(base_dir, "out")
            os.makedirs(dest_dir)
            self._create_tar(archive, "w:gz", [("./sub/ca.po", "tar-gz-content")])

            CompressedFileSet.uncompress(archive, True, dest_dir)

            with open(os.path.join(dest_dir, "sub", "ca.po"), "r") as f:
                self.assertEqual("tar-gz-content", f.read())

    def test_uncompress_tar_xz(self):
        with tempfile.TemporaryDirectory() as base_dir:
            archive = os.path.join(base_dir, "ca.tar.xz")
            dest_dir = os.path.join(base_dir, "out")
            os.makedirs(dest_dir)
            self._create_tar(archive, "w:xz", [("sub/ca.po", "tar-xz-content")])

            CompressedFileSet.uncompress(archive, True, dest_dir)

            with open(os.path.join(dest_dir, "sub", "ca.po"), "r") as f:
                self.assertEqual("tar-xz-content", f.read())

    def test_uncompress_gz(self):
        with tempfile.TemporaryDirectory() as base_dir:
            archive = os.path.join(base_dir, "ca.po.gz")
            dest_dir = os.path.join(base_dir, "out")
            os.makedirs(dest_dir)
            with gzip.open(archive, "wb") as gz:
                gz.write(b"gz-content")

            CompressedFileSet.uncompress(archive, True, dest_dir)

            with open(os.path.join(dest_dir, "ca.po"), "rb") as f:
                self.assertEqual(b"gz-content", f.read())

    def test_uncompress_shell_metacharacters_in_filename(self):
        with tempfile.TemporaryDirectory() as base_dir:
            dest_dir = os.path.join(base_dir, "out")
            os.makedirs(dest_dir)
            marker = os.path.join(base_dir, "injected")

            old_cwd = os.getcwd()
            os.chdir(base_dir)
            try:
                zip_path = os.path.join(base_dir, "a;touch injected;.zip")
                self._create_zip(zip_path, [("from_zip.po", "zip-ok")])
                CompressedFileSet.uncompress(zip_path, True, dest_dir)

                tar_path = os.path.join(base_dir, "a;touch injected;.tar.gz")
                self._create_tar(tar_path, "w:gz", [("from_tar.po", "tar-ok")])
                CompressedFileSet.uncompress(tar_path, True, dest_dir)

                gz_path = os.path.join(base_dir, "a;touch injected;.gz")
                with gzip.open(gz_path, "wb") as gz:
                    gz.write(b"gz-ok")
                CompressedFileSet.uncompress(gz_path, True, dest_dir)
            finally:
                os.chdir(old_cwd)

            self.assertFalse(os.path.exists(marker))
            self.assertTrue(os.path.isfile(os.path.join(dest_dir, "from_zip.po")))
            self.assertTrue(os.path.isfile(os.path.join(dest_dir, "from_tar.po")))
            self.assertTrue(os.path.isfile(os.path.join(dest_dir, "ca.po")))

    def test_uncompress_zip_blocks_path_traversal_and_symlinks(self):
        with tempfile.TemporaryDirectory() as base_dir:
            archive = os.path.join(base_dir, "malicious.zip")
            dest_dir = os.path.join(base_dir, "nested", "out")
            os.makedirs(dest_dir)
            abs_target = os.path.join(base_dir, "abs_escape.po")

            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("../../escape.po", "evil")
                zf.writestr("..\\..\\win_escape.po", "evil-win")
                zf.writestr(abs_target, "evil-abs")
                symlink_info = zipfile.ZipInfo("evil_link")
                symlink_info.create_system = 3
                symlink_info.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(symlink_info, "/etc/passwd")
                zf.writestr("safe/ca.po", "good")

            with self.assertLogs(level="ERROR"):
                CompressedFileSet.uncompress(archive, True, dest_dir)

            self.assertFalse(os.path.exists(os.path.join(base_dir, "escape.po")))
            self.assertFalse(os.path.exists(os.path.join(dest_dir, "escape.po")))
            self.assertFalse(os.path.exists(os.path.join(dest_dir, "win_escape.po")))
            self.assertFalse(os.path.exists(abs_target))
            self.assertFalse(os.path.lexists(os.path.join(dest_dir, "evil_link")))
            self.assertTrue(os.path.isfile(os.path.join(dest_dir, "safe", "ca.po")))

    def test_uncompress_tar_blocks_path_traversal_and_symlinks(self):
        with tempfile.TemporaryDirectory() as base_dir:
            archive = os.path.join(base_dir, "malicious.tar.gz")
            dest_dir = os.path.join(base_dir, "nested", "out")
            os.makedirs(dest_dir)
            abs_target = os.path.join(base_dir, "abs_escape.po")

            with tarfile.open(archive, "w:gz") as tf:
                for bad_name in ("../../escape.po", abs_target):
                    data = b"evil"
                    info = tarfile.TarInfo(name=bad_name)
                    info.size = len(data)
                    tf.addfile(info, io.BytesIO(data))

                rel_link = tarfile.TarInfo(name="bad_rel_link")
                rel_link.type = tarfile.SYMTYPE
                rel_link.linkname = "../../escape.po"
                tf.addfile(rel_link)

                abs_link = tarfile.TarInfo(name="bad_abs_link")
                abs_link.type = tarfile.SYMTYPE
                abs_link.linkname = "/etc/passwd"
                tf.addfile(abs_link)

                hard_link = tarfile.TarInfo(name="bad_hard_link")
                hard_link.type = tarfile.LNKTYPE
                hard_link.linkname = "/etc/passwd"
                tf.addfile(hard_link)

                good_data = b"good"
                good_info = tarfile.TarInfo(name="safe/ca.po")
                good_info.size = len(good_data)
                tf.addfile(good_info, io.BytesIO(good_data))

            with self.assertLogs(level="ERROR"):
                CompressedFileSet.uncompress(archive, True, dest_dir)

            self.assertFalse(os.path.exists(os.path.join(base_dir, "escape.po")))
            self.assertFalse(os.path.exists(abs_target))
            self.assertFalse(os.path.lexists(os.path.join(dest_dir, "bad_rel_link")))
            self.assertFalse(os.path.lexists(os.path.join(dest_dir, "bad_abs_link")))
            self.assertFalse(os.path.lexists(os.path.join(dest_dir, "bad_hard_link")))
            self.assertTrue(os.path.isfile(os.path.join(dest_dir, "safe", "ca.po")))

    def test_uncompress_corrupt_archives_handled_gracefully(self):
        with tempfile.TemporaryDirectory() as base_dir:
            dest_dir = os.path.join(base_dir, "out")
            os.makedirs(dest_dir)

            for name in ("bad.zip", "bad.tar.gz", "bad.gz"):
                bad_path = os.path.join(base_dir, name)
                with open(bad_path, "wb") as f:
                    f.write(b"not a valid archive")
                with self.assertLogs(level="ERROR"):
                    CompressedFileSet.uncompress(bad_path, True, dest_dir)

            self.assertFalse(os.path.exists(os.path.join(dest_dir, "ca.po")))

    def test_do_does_not_collide_in_cwd(self):
        with tempfile.TemporaryDirectory() as work_dir:
            existing_cwd_file = os.path.join(work_dir, "ca.zip")
            with open(existing_cwd_file, "wb") as f:
                f.write(b"other-worker-archive")

            downloaded_paths = []

            def fake_get_file(self_dl, url, filename, headers=None):
                downloaded_paths.append(os.path.realpath(filename))
                with zipfile.ZipFile(filename, "w") as zf:
                    zf.writestr("ca.po", "translated")

            old_cwd = os.getcwd()
            os.chdir(work_dir)
            try:
                fs = CompressedFileSet(
                    "ProjectA",
                    "projecta",
                    "ProjectA",
                    "https://example.org/ca.zip",
                    "ca.zip",
                )
                os.makedirs(fs.temp_dir, exist_ok=True)
                try:
                    with (
                        patch(
                            "builder.compressedfileset.DownloadFile.get_file",
                            fake_get_file,
                        ),
                        patch.object(fs, "build"),
                    ):
                        fs.do()

                    self.assertEqual(1, len(downloaded_paths))
                    self.assertNotEqual(
                        os.path.realpath(existing_cwd_file), downloaded_paths[0]
                    )
                    self.assertTrue(os.path.exists(existing_cwd_file))
                    with open(existing_cwd_file, "rb") as f:
                        self.assertEqual(b"other-worker-archive", f.read())
                    self.assertTrue(os.path.isfile(os.path.join(fs.temp_dir, "ca.po")))
                finally:
                    fs._remove_tmp_directory()
            finally:
                os.chdir(old_cwd)

    def test_crawler_download_links_sanitizes_filename(self):
        with tempfile.TemporaryDirectory() as dest_dir:
            fs = CrawlFileSet(
                "gnutools",
                "gnutools",
                "gnutools",
                "https://example.org/team/ca.html",
                "",
            )
            fs.set_retrieval_pattern(r"https://example\.org/ca/.*")
            os.makedirs(fs.temp_dir, exist_ok=True)
            try:
                downloaded = []

                def fake_get_file(self_dl, url, filename, headers=None):
                    downloaded.append((url, filename))

                links = [
                    "https://example.org/ca/..",
                    "https://example.org/ca/",
                    "https://example.org/ca/pkg.tar.gz?download=1",
                ]
                with (
                    patch(
                        "builder.crawlerfileset.DownloadFile.get_file",
                        fake_get_file,
                    ),
                    patch("builder.crawlerfileset.CompressedFileSet.uncompress"),
                    self.assertLogs(level="ERROR"),
                ):
                    fs._download_links(links, dest_dir)

                self.assertEqual(
                    [
                        (
                            "https://example.org/ca/pkg.tar.gz?download=1",
                            os.path.join(dest_dir, "pkg.tar.gz"),
                        )
                    ],
                    downloaded,
                )
            finally:
                fs._remove_tmp_directory()


if __name__ == "__main__":
    unittest.main()
