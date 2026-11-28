// electron-builder afterPack hook: puts the Desktop Sidekicks icon and name into the Windows .exe.
// electron-builder normally does this with rcedit, which needs Wine on Linux (Wine crashes in the cloud
// container), so the build used signAndEditExecutable=false and the .exe showed Electron's default icon.
// resedit edits the .exe's resources in plain JavaScript, so it works on any computer.
const fs = require('fs');
const path = require('path');

exports.default = async function winIcon(context) {
  if (context.electronPlatformName !== 'win32') return;
  const { NtExecutable, NtExecutableResource, Resource, Data } = await import('resedit');
  const exe = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.exe`);
  const ico = path.join(__dirname, '..', 'build', 'icon.ico');
  const pe = NtExecutable.from(fs.readFileSync(exe));
  const res = NtExecutableResource.from(pe);
  const icon = Data.IconFile.from(fs.readFileSync(ico));
  // replace Electron's icon group (id 1) with ours
  const groups = Resource.IconGroupEntry.fromEntries(res.entries);
  const lang = groups.length ? groups[0].lang : 1033;
  const id = groups.length ? groups[0].id : 1;
  Resource.IconGroupEntry.replaceIconsForResource(res.entries, id, lang, icon.icons.map((i) => i.data));
  // file details (Properties > Details, Task Manager name)
  const v = Resource.VersionInfo.fromEntries(res.entries)[0];
  if (v) {
    const version = context.packager.appInfo.version;
    const [a, b, c] = version.split('.').map((n) => parseInt(n, 10) || 0);
    v.setFileVersion(a, b, c, 0, lang);
    v.setProductVersion(a, b, c, 0, lang);
    v.setStringValues({ lang, codepage: 1200 }, {
      FileDescription: 'Desktop Sidekicks', ProductName: 'Desktop Sidekicks', CompanyName: 'Desktop Sidekicks',
      OriginalFilename: 'Desktop Sidekicks.exe', InternalName: 'Desktop Sidekicks', LegalCopyright: '',
    });
    v.outputToResourceEntries(res.entries);
  }
  res.outputResource(pe);
  fs.writeFileSync(exe, Buffer.from(pe.generate()));
  console.log('  • Windows icon and file details set (resedit)');
};
