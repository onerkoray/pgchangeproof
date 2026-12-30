//! Fixed inventory transport. Semantic validation belongs to the caller.
//! Archive data cannot specify a filename, link, permission or extraction path.
use anyhow::{Context, Result, ensure};
#[cfg(unix)]
use rustix::fs::{CWD, RenameFlags, renameat_with};
#[cfg(unix)]
use std::fs::File;
#[cfg(unix)]
use std::os::unix::fs::OpenOptionsExt;
use std::{
    fs::{self, OpenOptions},
    io::{Read, Write},
    path::Path,
};
const MAGIC: &[u8; 8] = b"PCPEV01\n";
pub const NAMES: [&str; 4] = [
    "manifest.json",
    "observations.json",
    "report.json",
    "summary.md",
];
const LIMITS: [usize; 4] = [16384, 4194304, 4194304, 4194304];
const MAX: usize = 8 + 16 + 16384 + 3 * 4194304;
pub struct Snapshot(pub [Vec<u8>; 4]);

#[cfg(unix)]
fn bounded(path: &Path, limit: usize) -> Result<Vec<u8>> {
    let f = OpenOptions::new()
        .read(true)
        .custom_flags((rustix::fs::OFlags::NOFOLLOW | rustix::fs::OFlags::NONBLOCK).bits() as i32)
        .open(path)?;
    let m = f.metadata()?;
    ensure!(m.is_file() && m.len() > 0 && m.len() <= limit as u64);
    let mut buf = Vec::with_capacity(m.len() as usize);
    f.take(limit as u64 + 1).read_to_end(&mut buf)?;
    ensure!(buf.len() == m.len() as usize);
    Ok(buf)
}
#[cfg(not(unix))]
fn bounded(path: &Path, limit: usize) -> Result<Vec<u8>> {
    let sm = path.symlink_metadata()?;
    ensure!(sm.is_file() && sm.len() > 0 && sm.len() <= limit as u64);
    let f = OpenOptions::new().read(true).open(path)?;
    let m = f.metadata()?;
    ensure!(m.is_file() && m.len() == sm.len());
    let mut buf = Vec::with_capacity(m.len() as usize);
    f.take(limit as u64 + 1).read_to_end(&mut buf)?;
    ensure!(buf.len() == m.len() as usize);
    Ok(buf)
}
pub fn absent(path: &Path) -> bool {
    path.symlink_metadata()
        .is_err_and(|e| e.kind() == std::io::ErrorKind::NotFound)
}
fn parent(path: &Path) -> Result<&Path> {
    let dir = path
        .parent()
        .filter(|d| !d.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    fs::create_dir_all(dir)?;
    Ok(dir)
}
#[cfg(unix)]
fn publish(temp: &Path, dest: &Path, dir: &Path) -> Result<()> {
    renameat_with(CWD, temp, CWD, dest, RenameFlags::NOREPLACE)?;
    File::open(dir)?.sync_all()?;
    Ok(())
}
impl Snapshot {
    fn check(&self) -> Result<()> {
        for (b, cap) in self.0.iter().zip(LIMITS) {
            ensure!(!b.is_empty() && b.len() <= cap)
        }
        Ok(())
    }
    pub fn open(root: &Path) -> Result<Self> {
        let meta = root.symlink_metadata()?;
        if meta.is_file() {
            return Self::decode(&bounded(root, MAX)?);
        }
        ensure!(meta.is_dir() && fs::read_dir(root)?.take(5).count() == 4);
        let mut parts = Self(Default::default());
        for (i, name) in NAMES.iter().enumerate() {
            parts.0[i] = bounded(&root.join(name), LIMITS[i])?;
        }
        Ok(parts)
    }
    pub fn decode(raw: &[u8]) -> Result<Self> {
        let mut src = raw.strip_prefix(MAGIC).context("archive version")?;
        let mut parts = Self(Default::default());
        for (v, cap) in parts.0.iter_mut().zip(LIMITS) {
            let n = u32::from_be_bytes(src.get(..4).context("frame")?.try_into()?) as usize;
            ensure!(n > 0 && n <= cap && src.len() - 4 >= n);
            v.extend_from_slice(&src[4..4 + n]);
            src = &src[4 + n..];
        }
        ensure!(src.is_empty());
        Ok(parts)
    }
    pub fn encode(&self) -> Result<Vec<u8>> {
        self.check()?;
        let mut out = MAGIC.to_vec();
        for v in &self.0 {
            out.extend((v.len() as u32).to_be_bytes());
            out.extend_from_slice(v);
        }
        Ok(out)
    }
    #[cfg(unix)]
    pub fn write_archive(&self, path: &Path) -> Result<()> {
        let dir = parent(path)?;
        let mut tmp = tempfile::NamedTempFile::new_in(dir)?;
        tmp.write_all(&self.encode()?)?;
        tmp.as_file().sync_all()?;
        publish(tmp.path(), path, dir)
    }
    #[cfg(not(unix))]
    pub fn write_archive(&self, path: &Path) -> Result<()> {
        let encoded = self.encode()?;
        let _dir = parent(path)?;
        let mut file = OpenOptions::new().write(true).create_new(true).open(path)?;
        let res = (|| -> Result<()> {
            file.write_all(&encoded)?;
            file.sync_all()?;
            Ok(())
        })();
        drop(file);
        if let Err(err) = res {
            let _ = fs::remove_file(path);
            return Err(err);
        }
        Ok(())
    }
    #[cfg(unix)]
    pub fn write_directory(&self, path: &Path) -> Result<()> {
        self.check()?;
        let dir = parent(path)?;
        let tmp = tempfile::tempdir_in(dir)?;
        for (name, bytes) in NAMES.iter().zip(&self.0) {
            let mut file = OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(0o600)
                .open(tmp.path().join(name))?;
            file.write_all(bytes)?;
            file.sync_all()?;
        }
        File::open(tmp.path())?.sync_all()?;
        publish(tmp.path(), path, dir)
    }
    #[cfg(not(unix))]
    pub fn write_directory(&self, path: &Path) -> Result<()> {
        self.check()?;
        let _dir = parent(path)?;
        fs::create_dir(path)?;
        let res = (|| -> Result<()> {
            for (name, bytes) in NAMES.iter().zip(&self.0) {
                let mut file = OpenOptions::new()
                    .write(true)
                    .create_new(true)
                    .open(path.join(name))?;
                file.write_all(bytes)?;
                file.sync_all()?;
            }
            Ok(())
        })();
        if let Err(err) = res {
            let _ = fs::remove_dir_all(path);
            return Err(err);
        }
        Ok(())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn sample() -> Snapshot {
        Snapshot([vec![1], vec![2], vec![3], vec![4]])
    }
    #[test]
    fn every_truncation_rejected() {
        let mut bytes = sample().encode().unwrap();
        for n in 0..bytes.len() {
            assert!(Snapshot::decode(&bytes[..n]).is_err())
        }
        assert_eq!(Snapshot::decode(&bytes).unwrap().0, sample().0);
        bytes.push(0);
        assert!(Snapshot::decode(&bytes).is_err())
    }
    #[test]
    fn malformed_frames() {
        let bytes = sample().encode().unwrap();
        for offset in [8, 13, 18, 23] {
            for n in [0u32, 4194305, u32::MAX] {
                let mut b = bytes.clone();
                b[offset..offset + 4].copy_from_slice(&n.to_be_bytes());
                assert!(Snapshot::decode(&b).is_err())
            }
        }
    }
    #[test]
    fn no_overwrite_including_empty_directory() {
        let d = tempfile::tempdir().unwrap();
        let f = d.path().join("existing");
        fs::create_dir(&f).unwrap();
        assert!(sample().write_directory(&f).is_err());
        assert_eq!(fs::read_dir(f).unwrap().count(), 0);
    }
    #[test]
    fn competing_publishers() {
        let dir = tempfile::tempdir().unwrap();
        for packed in [false, true] {
            let path = dir.path().join(if packed { "file" } else { "dir" });
            let ok = std::thread::scope(|scope| {
                let hs: Vec<_> = (0..8)
                    .map(|_| {
                        scope.spawn(|| {
                            if packed {
                                sample().write_archive(&path)
                            } else {
                                sample().write_directory(&path)
                            }
                        })
                    })
                    .collect();
                hs.into_iter()
                    .map(|h| h.join().unwrap())
                    .filter(Result::is_ok)
                    .count()
            });
            assert_eq!(ok, 1);
            assert_eq!(Snapshot::open(&path).unwrap().0, sample().0)
        }
    }
}
