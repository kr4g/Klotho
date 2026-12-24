"""fetch_samples puts the file in *dest*, whatever kind of link it came from."""
import io
import sys
import types
import zipfile

import pytest

from klotho import fetch_samples

DRIVE = 'https://drive.google.com/file/d/abc123/view?usp=sharing'


def _zip_bytes(**members):
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, 'w') as zf:
        for name, data in members.items():
            zf.writestr(f'{name}.wav', data)
    return bio.getvalue()


@pytest.fixture
def drive(monkeypatch):
    """A stand-in for gdown: the name comes from Drive, not from the URL."""
    calls = []
    files = {}

    def download(url, output, quiet, fuzzy):
        calls.append(output)
        if not files:
            return None
        (name, data), = files.items()
        path = output + name       # gdown joins a trailing '/' and its name
        with open(path, 'wb') as f:
            f.write(data)
        return path

    monkeypatch.setitem(sys.modules, 'gdown',
                        types.SimpleNamespace(download=download))
    return types.SimpleNamespace(files=files, calls=calls)


def _tree(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob('*')
                  if p.is_file())


def test_a_single_drive_file_lands_in_dest(drive, tmp_path):
    drive.files['kick.wav'] = b'kick'
    dest = tmp_path / 'samples'
    assert fetch_samples(DRIVE, dest=dest) == dest
    assert (dest / 'kick.wav').read_bytes() == b'kick'
    assert _tree(tmp_path) == ['samples/kick.wav']
    assert [p.name for p in tmp_path.iterdir()] == ['samples']


def test_a_second_run_does_not_download_a_single_drive_file_again(drive, tmp_path):
    drive.files['kick.wav'] = b'kick'
    fetch_samples(DRIVE, dest=tmp_path / 'samples')
    fetch_samples(DRIVE, dest=tmp_path / 'samples')
    assert len(drive.calls) == 1


def test_overwrite_replaces_the_file_in_dest(drive, tmp_path):
    drive.files['kick.wav'] = b'old'
    fetch_samples(DRIVE, dest=tmp_path / 'samples')
    drive.files['kick.wav'] = b'new'
    fetch_samples(DRIVE, dest=tmp_path / 'samples', overwrite=True)
    assert (tmp_path / 'samples' / 'kick.wav').read_bytes() == b'new'


def test_a_file_beside_dest_with_the_same_name_is_left_alone(drive, tmp_path):
    (tmp_path / 'kick.wav').write_bytes(b'mine')
    drive.files['kick.wav'] = b'theirs'
    fetch_samples(DRIVE, dest=tmp_path / 'samples')
    assert (tmp_path / 'kick.wav').read_bytes() == b'mine'
    assert (tmp_path / 'samples' / 'kick.wav').read_bytes() == b'theirs'


def test_a_drive_archive_is_unpacked_and_kept_beside_dest(drive, tmp_path):
    drive.files['kit.zip'] = _zip_bytes(kick=b'k', snare=b's')
    fetch_samples(DRIVE, dest=tmp_path / 'samples')
    assert _tree(tmp_path) == ['kit.zip', 'samples/kick.wav', 'samples/snare.wav']


def test_a_relative_dest_works_from_the_working_directory(drive, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    drive.files['kick.wav'] = b'kick'
    fetch_samples(DRIVE)
    assert _tree(tmp_path) == ['samples/kick.wav']


def test_an_archive_that_is_not_unpacked_is_one_more_file_in_dest(drive, tmp_path):
    drive.files['kit.zip'] = _zip_bytes(kick=b'k')
    fetch_samples(DRIVE, dest=tmp_path / 'a', unzip=False)
    assert _tree(tmp_path) == ['a/kit.zip']
    source = tmp_path / 'kit.zip'
    source.write_bytes(_zip_bytes(kick=b'k'))
    fetch_samples(source.as_uri(), dest=tmp_path / 'b' / 'c', unzip=False)
    assert _tree(tmp_path / 'b') == ['c/kit.zip']


def test_a_plain_link_to_a_file_still_lands_in_dest(tmp_path):
    source = tmp_path / 'hat.wav'
    source.write_bytes(b'hat')
    fetch_samples(source.as_uri(), dest=tmp_path / 'x' / 'samples')
    assert _tree(tmp_path / 'x') == ['samples/hat.wav']


def test_a_link_that_is_not_shared_leaves_nothing_behind(drive, tmp_path):
    with pytest.raises(RuntimeError, match='Anyone with the link'):
        fetch_samples(DRIVE, dest=tmp_path / 'samples')
    assert _tree(tmp_path) == []
    drive.files['kick.wav'] = b'kick'
    fetch_samples(DRIVE, dest=tmp_path / 'samples')
    assert _tree(tmp_path) == ['samples/kick.wav']


@pytest.mark.parametrize('name, unzip', [('kit.zip', False), ('kit.zip', True), ('hit.wav', True)])
def test_a_download_that_is_cut_is_tried_again(monkeypatch, tmp_path, name, unzip):
    from klotho.utils import fetch

    class Cut(io.BytesIO):
        def read(self, *a):
            if self.tell():
                raise ConnectionError('cut')
            return super().read(4)

    monkeypatch.setattr(fetch, 'urlopen', lambda *a, **k: Cut(b'12345678'))
    for _ in range(2):
        with pytest.raises(ConnectionError):
            fetch_samples(f'https://example.org/{name}', dest=tmp_path / 'samples', unzip=unzip)
    assert not [p for p in tmp_path.rglob('*') if p.is_file()]
