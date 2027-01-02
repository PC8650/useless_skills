// Read-only byte preflight for Windows Script Host (JScript) and macOS JXA.
// Only the I/O adapters differ. Keep the scanner compatible with stock JScript.
// Targets are never executed, rendered, or parsed as documents.

var IS_WINDOWS = typeof WScript !== 'undefined';
var SEP = IS_WINDOWS ? '\\' : '/';
var BLOCK_SIZE = 1048576;
var MAGIC_BYTES = 16;
var WINDOW_SIZE = 4096;
var MIN_ENTROPY_WINDOW = 512;
var MAX_FILE_BYTES = 32 * BLOCK_SIZE;
var MAX_BATCH_BYTES = 128 * BLOCK_SIZE;
var MAX_FILES = 200;
var MAX_DEPTH = 32;
var MAX_ENTRIES = 2048;
var MAX_PATH_CHARS = 1024;
var USAGE = 'usage: file-gate.js <absolute-local-path> [...]';
var winFS = null;

if (!IS_WINDOWS) ObjC['import']('Foundation');

function osValue(value) {
  var t = typeof value;
  return t === 'number' || t === 'boolean' || t === 'string' ? value : ObjC.unwrap(value);
}

function isNil(value) { return value == null || value.isNil(); }

function fsObject() {
  if (!winFS) winFS = new ActiveXObject('Scripting.FileSystemObject');
  return winFS;
}

function parsePath(raw) {
  var p = String(raw), root, tail, parts, i, part, stem;
  if (!p || p.length > MAX_PATH_CHARS || /[\x00-\x1f\x7f]/.test(p)) return null;
  if (IS_WINDOWS) {
    p = p.replace(/\//g, '\\');
    if (!/^[A-Za-z]:\\/.test(p)) return null;
    root = p.substring(0, 3);
  } else {
    if (p.charAt(0) !== '/') return null;
    root = '/';
  }
  tail = p.substring(root.length);
  if (tail.charAt(tail.length - 1) === SEP) tail = tail.substring(0, tail.length - 1);
  parts = tail ? tail.split(SEP) : [];
  for (i = 0; i < parts.length; i++) {
    part = parts[i];
    if (!part || part === '.' || part === '..') return null;
    if (IS_WINDOWS) {
      if (/[<>:"|?*]/.test(part) || /[. ]$/.test(part)) return null;
      // Windows device aliases are path syntax, not a target-format dictionary.
      stem = part.split('.')[0].replace(/ +$/, '');
      if (/^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9\u00b9\u00b2\u00b3]|LPT[0-9\u00b9\u00b2\u00b3])$/i.test(stem)) return null;
    }
  }
  return { path: root + parts.join(SEP), root: root, parts: parts };
}

function childPath(dir, name) { return dir.charAt(dir.length - 1) === SEP ? dir + name : dir + SEP + name; }
function stopped(code, status) { return { kind: 'stopped', code: code, status: status }; }

function nativeInfo(path, ancestorOnly) {
  if (IS_WINDOWS) {
    var fs = fsObject(), dir = fs.FolderExists(path), item, attrs, size;
    if (!dir && !fs.FileExists(path)) return stopped('ERROR-NOT-FOUND', 'error');
    item = dir ? fs.GetFolder(path) : fs.GetFile(path);
    attrs = Number(item.Attributes);
    if (attrs & 0x400) return stopped('LINK-OR-REPARSE', 'skipped');
    if (attrs & 0x1000) return stopped('OFFLINE-ENTRY', 'skipped');
    // FSO does not expose timestamps on some drive roots. Ancestors only
    // need the path containment checks above; never synthesize a snapshot
    // for the final target if its metadata is unavailable.
    if (ancestorOnly) return dir ? { kind: 'dir' } : stopped('NOT-A-DIRECTORY', 'error');
    // Folder.Size is recursive; never ask for it.
    size = dir ? 0 : Number(item.Size);
    return { kind: dir ? 'dir' : 'file', size: size, stamp: String(item.DateLastModified), identity: String(item.DateCreated) };
  }
  var pool = $.NSAutoreleasePool.alloc.init;
  try {
    var fm = $.NSFileManager.defaultManager, fsAttrs = fm.attributesOfItemAtPathError(path, $());
    if (isNil(fsAttrs)) return stopped('ERROR-NOT-FOUND', 'error');
    var fileType = osValue(fsAttrs.objectForKey($.NSFileType));
    var isDir = fileType === osValue($.NSFileTypeDirectory);
    if (fileType === osValue($.NSFileTypeSymbolicLink)) return stopped('LINK-OR-REPARSE', 'skipped');
    if (!isDir && fileType !== osValue($.NSFileTypeRegular)) return stopped('NON-REGULAR-ENTRY', 'skipped');
    var url = $.NSURL.fileURLWithPath(path), local = Ref();
    if (!osValue(url.getResourceValueForKeyError(local, $.NSURLVolumeIsLocalKey, $())) || isNil(local[0])) {
      return stopped('VOLUME-UNKNOWN', 'error');
    }
    if (!osValue(local[0])) return stopped('NONLOCAL-VOLUME', 'skipped');
    var modified = fsAttrs.objectForKey($.NSFileModificationDate);
    var device = fsAttrs.objectForKey($.NSFileSystemNumber);
    var inode = fsAttrs.objectForKey($.NSFileSystemFileNumber);
    if (isNil(modified) || isNil(device) || isNil(inode)) return stopped('METADATA-ERROR', 'error');
    return {
      kind: isDir ? 'dir' : 'file',
      size: isDir ? 0 : Number(osValue(fsAttrs.objectForKey($.NSFileSize))),
      stamp: String(modified.timeIntervalSinceReferenceDate),
      identity: osValue(device.stringValue) + ':' + osValue(inode.stringValue)
    };
  } finally { pool.drain; }
}

function inspect(spec) {
  var path = spec.root, info, i;
  try {
    if (IS_WINDOWS && Number(fsObject().GetDrive(spec.root.substring(0, 2)).DriveType) !== 2) {
      return stopped('NONLOCAL-OR-UNSUPPORTED-VOLUME', 'skipped');
    }
    for (i = 0; ; i++) {
      info = nativeInfo(path, i < spec.parts.length);
      if (info.kind === 'stopped' || i === spec.parts.length) return info;
      if (info.kind !== 'dir') return stopped('NOT-A-DIRECTORY', 'error');
      path = childPath(path, spec.parts[i]);
    }
  } catch (e) { return stopped('METADATA-ERROR', 'error'); }
}

function sameSnapshot(a, b) {
  return a.kind === b.kind && a.size === b.size && a.stamp === b.stamp && a.identity === b.identity;
}

function windowsChildren(collection, visit) {
  var it = new Enumerator(collection);
  for (; !it.atEnd(); it.moveNext()) if (!visit(String(it.item().Name))) return false;
  return true;
}

function eachChild(path, visit) {
  if (IS_WINDOWS) {
    var folder = fsObject().GetFolder(path);
    return windowsChildren(folder.Files, visit) && windowsChildren(folder.SubFolders, visit);
  }
  var pool = $.NSAutoreleasePool.alloc.init;
  try {
    var fm = $.NSFileManager.defaultManager;
    if (!osValue(fm.isReadableFileAtPath(path))) throw new Error('cannot list directory');
    var url = $.NSURL.fileURLWithPathIsDirectory(path, true);
    var enumerator = fm.enumeratorAtURLIncludingPropertiesForKeysOptionsErrorHandler(url, $(), $.NSDirectoryEnumerationSkipsSubdirectoryDescendants, $());
    if (isNil(enumerator)) throw new Error('cannot list directory');
    for (;;) {
      var itemPool = $.NSAutoreleasePool.alloc.init;
      try {
        var itemUrl = enumerator.nextObject;
        if (isNil(itemUrl)) return true;
        if (!visit(String(osValue(itemUrl.lastPathComponent)))) return false;
      } finally { itemPool.drain; }
    }
  } finally { pool.drain; }
}

// The native adapters generate Base64 only to transport raw bytes across
// their bridges. The target is never loaded into a document parser, and
// any Base64 inside its content remains ordinary input bytes.
var base64Map = [];
var alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
for (var mapIndex = 0; mapIndex < alphabet.length; mapIndex++) base64Map[alphabet.charCodeAt(mapIndex)] = mapIndex;

function bridgeBytes(text, size) {
  if (text.length !== Math.ceil(size / 3) * 4) throw new Error('invalid byte transport length');
  var bytes = new Array(size), i, j = 0, a, b, c, d, remain;
  for (i = 0; i < text.length; i += 4) {
    remain = size - j;
    a = base64Map[text.charCodeAt(i)]; b = base64Map[text.charCodeAt(i + 1)];
    c = base64Map[text.charCodeAt(i + 2)]; d = base64Map[text.charCodeAt(i + 3)];
    if (a === undefined || b === undefined || (remain > 1 ? c === undefined : text.charAt(i + 2) !== '=') ||
        (remain > 2 ? d === undefined : text.charAt(i + 3) !== '=')) throw new Error('invalid byte transport');
    bytes[j++] = (a << 2) | (b >> 4);
    if (remain > 1) bytes[j++] = ((b & 15) << 4) | (c >> 2);
    if (remain > 2) bytes[j++] = ((c & 3) << 6) | d;
  }
  return bytes;
}

function openReader(path, size) {
  if (IS_WINDOWS) {
    var stream = new ActiveXObject('ADODB.Stream'), opened = false, doc = null, node = null;
    try {
      stream.Type = 1; stream.Open(); opened = true;
      // The caller checks the per-file and batch budgets before this method.
      // ADO may buffer the whole file; this is not an OS memory sandbox.
      stream.LoadFromFile(path);
      if (Number(stream.Size) !== size) throw new Error('file size changed before read');
      // ADO returns a byte SAFEARRAY, which VBArray cannot reliably unpack.
      // Use a detached, typed node as a byte encoder, never as an XML parser.
      doc = new ActiveXObject('MSXML2.DOMDocument.6.0');
      doc.resolveExternals = false;
      doc.validateOnParse = false;
      doc.setProperty('ProhibitDTD', true);
      node = doc.createElement('bytes');
      node.dataType = 'bin.base64';
      doc = null;
      return {
        read: function (count) {
          if (stream.EOS) return [];
          var start = Number(stream.Position), raw = stream.Read(count);
          var n = Number(stream.Position) - start;
          if (!isFinite(n) || n < 0 || n > count || n !== Math.floor(n)) throw new Error('invalid byte count');
          if (!n) return [];
          node.nodeTypedValue = raw;
          return bridgeBytes(String(node.text).replace(/[\t\r\n ]/g, ''), n);
        },
        close: function () { try { stream.Close(); } finally { node = null; stream = null; } }
      };
    } catch (e) {
      if (opened) { try { stream.Close(); } catch (closeError) { /* still fail closed */ } }
      node = null; doc = null; stream = null;
      throw e;
    }
  }
  var handle = $.NSFileHandle.fileHandleForReadingAtPath(path);
  if (isNil(handle)) throw new Error('cannot open file');
  return {
    read: function (count) {
      var pool = $.NSAutoreleasePool.alloc.init;
      try {
        var data = handle.readDataOfLength(count);
        if (isNil(data)) throw new Error('no byte buffer');
        var n = Number(data.length);
        if (n < 0 || n > count || n !== Math.floor(n)) throw new Error('invalid byte count');
        return n ? bridgeBytes(osValue(data.base64EncodedStringWithOptions(0)), n) : [];
      } finally { pool.drain; }
    },
    close: function () { try { handle.closeFile; } finally { handle = null; } }
  };
}

function zeros(count) {
  var values = new Array(count), i;
  for (i = 0; i < count; i++) values[i] = 0;
  return values;
}

var logCounts = zeros(WINDOW_SIZE + 1);
for (var logIndex = 1; logIndex < logCounts.length; logIndex++) logCounts[logIndex] = logIndex * Math.log(logIndex) / Math.LN2;

function newScan() {
  return {
    total: 0, blocks: 0, magic: '-', hist: zeros(256), winHist: zeros(256), winBytes: 0, winUnits: 0, winControls: 0, winFormat: 0,
    windowWeight: 0, windowMean: 0, windowM2: 0, peakEntropy: 0, localControl: false, localFormat: false,
    encoding: 'utf8', utfBad: false, need: 0, cp: 0, lo: 0x80, hi: 0xbf, firstByte: -1, highSurrogate: -1,
    units: 0, nul: 0, controls: 0, format: 0, bidi: 0, gbkPending: false, gbkBad: false, gbkPairs: 0
  };
}

function finishWindow(s, length, units, controls, format) {
  if (!length) return;
  var b, n, sum = 0;
  for (b = 0; b < 256; b++) {
    n = s.winHist[b];
    if (n) { s.hist[b] += n; sum += logCounts[n]; s.winHist[b] = 0; }
  }
  if (length >= MIN_ENTROPY_WINDOW) {
    var h = (logCounts[length] - sum) / length, delta = h - s.windowMean;
    s.windowWeight += length;
    s.windowMean += delta * length / s.windowWeight;
    s.windowM2 += length * delta * (h - s.windowMean);
    if (h > s.peakEntropy) s.peakEntropy = h;
  }
  if (controls >= 4 && controls * 20 > units) s.localControl = true;
  if (format >= 4 && format * 1024 > 4 * length) s.localFormat = true;
}

function observe(s, bytes) {
  var skip = 0, i, b, point, unit, prefix;
  // The reader supplies a full first block (or the entire short file).
  if (!s.blocks) {
    // Offset zero, before BOM handling. Report raw bytes as hex, not a
    // matched signature; never decode the prefix as text or reopen the file.
    prefix = '';
    for (i = 0; i < Math.min(MAGIC_BYTES, bytes.length); i++) {
      prefix += ('0' + bytes[i].toString(16)).slice(-2);
    }
    s.magic = prefix || '-';
    if (bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) { s.encoding = 'utf8-bom'; skip = 3; }
    else if (bytes[0] === 0xff && bytes[1] === 0xfe) { s.encoding = 'utf16le'; skip = 2; }
    else if (bytes[0] === 0xfe && bytes[1] === 0xff) { s.encoding = 'utf16be'; skip = 2; }
  }
  var utf16 = s.encoding === 'utf16le' || s.encoding === 'utf16be', little = s.encoding === 'utf16le';
  var utfBad = s.utfBad, need = s.need, cp = s.cp, lo = s.lo, hi = s.hi;
  var first = s.firstByte, surrogate = s.highSurrogate, gbkBad = s.gbkBad, gbkPending = s.gbkPending;
  var length = s.winBytes, units = s.winUnits, controls = s.winControls, format = s.winFormat;
  var scalarCount = s.units, bins = s.winHist;
  for (i = 0; i < bytes.length; i++) {
    b = bytes[i]; bins[b]++; point = -1;
    if (i >= skip) {
      if (!utfBad) {
        if (utf16) {
          if (first < 0) first = b;
          else {
            unit = little ? (first | (b << 8)) : ((first << 8) | b); first = -1;
            if (surrogate >= 0) {
              if (unit >= 0xdc00 && unit <= 0xdfff) point = 0x10000 + ((surrogate - 0xd800) << 10) + unit - 0xdc00;
              else utfBad = true;
              surrogate = -1;
            } else if (unit >= 0xd800 && unit <= 0xdbff) surrogate = unit;
            else if (unit >= 0xdc00 && unit <= 0xdfff) utfBad = true;
            else point = unit;
          }
        } else if (need) {
          if (b < lo || b > hi) utfBad = true;
          else {
            cp = (cp << 6) | (b & 63); need--; lo = 0x80; hi = 0xbf;
            if (!need) point = cp;
          }
        } else if (b < 0x80) point = b;
        else if (b >= 0xc2 && b <= 0xdf) { cp = b & 31; need = 1; }
        else if (b >= 0xe0 && b <= 0xef) {
          cp = b & 15; need = 2; lo = b === 0xe0 ? 0xa0 : 0x80; hi = b === 0xed ? 0x9f : 0xbf;
        } else if (b >= 0xf0 && b <= 0xf4) {
          cp = b & 7; need = 3; lo = b === 0xf0 ? 0x90 : 0x80; hi = b === 0xf4 ? 0x8f : 0xbf;
        } else utfBad = true;
      }
      if (s.encoding === 'utf8' && !gbkBad) {
        if (gbkPending) {
          if (b >= 0x40 && b <= 0xfe && b !== 0x7f) s.gbkPairs++;
          else gbkBad = true;
          gbkPending = false;
        } else if (b >= 0x81 && b <= 0xfe) gbkPending = true;
        else if (b >= 0x80) gbkBad = true;
      }
      if (point >= 0) {
        units++; scalarCount++;
        if (!point) s.nul++;
        else if ((point < 0x20 && point !== 9 && point !== 10 && point !== 13) || (point >= 0x7f && point <= 0x9f)) {
          controls++; s.controls++;
        } else if ((point >= 0x202a && point <= 0x202e) || (point >= 0x2066 && point <= 0x2069)) {
          s.bidi++;
        } else if ((point >= 0x200b && point <= 0x200f) || (point >= 0x2060 && point <= 0x2064) || point === 0xfeff) {
          format++; s.format++;
        }
      }
    }
    if (++length === WINDOW_SIZE) { finishWindow(s, length, units, controls, format); length = units = controls = format = 0; }
  }
  s.total += bytes.length; s.blocks++;
  s.utfBad = utfBad; s.need = need; s.cp = cp; s.lo = lo; s.hi = hi; s.firstByte = first; s.highSurrogate = surrogate;
  s.gbkBad = gbkBad; s.gbkPending = gbkPending; s.units = scalarCount;
  s.winBytes = length; s.winUnits = units; s.winControls = controls; s.winFormat = format;
}

function scanFull(spec, info) {
  var state = newScan(), reader = null, issue = '', requested, bytes;
  try {
    reader = openReader(spec.path, info.size);
    while (state.total < info.size) {
      requested = Math.min(BLOCK_SIZE, info.size - state.total);
      bytes = reader.read(requested);
      if (bytes.length && bytes.length <= requested) observe(state, bytes);
      if (bytes.length !== requested) { issue = 'SHORT-READ'; break; }
    }
    if (!issue && reader.read(1).length) issue = 'FILE-CHANGED';
  } catch (e) { issue = 'READ-ERROR'; }
  finally {
    bytes = null;
    if (reader) {
      try { reader.close(); } catch (e2) { if (!issue) issue = 'CLOSE-ERROR'; }
    }
  }
  if (!issue && !sameSnapshot(info, inspect(spec))) issue = 'FILE-CHANGED';
  return { state: state, issue: issue };
}

function measure(s) {
  finishWindow(s, s.winBytes, s.winUnits, s.winControls, s.winFormat);
  var invalid = s.utfBad || s.need > 0 || s.firstByte >= 0 || s.highSurrogate >= 0;
  var encoding = s.encoding, type = 'TEXT', legacy = false, entropy = 0;
  var i, n, p, rawControls = 0, c1 = 0, ascii = 0, high = 0, upper = 0;
  for (i = 0; i < s.hist.length; i++) {
    n = s.hist[i]; if (!n) continue;
    p = n / s.total; entropy -= p * Math.log(p) / Math.LN2;
    if (i === 9 || i === 10 || i === 13 || (i >= 0x20 && i < 0x7f)) ascii += n;
    else if ((i > 0 && i < 0x20) || i === 0x7f) rawControls += n;
    if (i >= 0x80) high += n;
    if (i >= 0x80 && i <= 0x9f) c1 += n;
    if (i >= 0xa0) upper += n;
  }
  var dossier = [], nul = invalid ? s.hist[0] : s.nul, controls = s.controls, units = s.units;
  if (invalid) {
    if (encoding !== 'utf8') { type = 'BIN'; dossier.push('invalid-bom-encoding'); }
    else {
      dossier.push('utf8-invalid');
      if (!s.gbkBad && !s.gbkPending && s.gbkPairs > 0) encoding = 'gbk';
      else if (s.total && ascii / s.total >= 0.20 && (ascii + upper) / s.total >= 0.90) encoding = 'ansi';
      else type = 'BIN';
      legacy = type === 'TEXT';
    }
    units = s.total; controls = rawControls + (encoding === 'ansi' ? c1 : 0);
  }
  var density = controls / Math.max(1, units);
  if (nul || density > 0.05) type = 'BIN';
  var variance = s.windowWeight ? s.windowM2 / s.windowWeight : 0;
  var hiEntropy = entropy > 7, localHi = s.peakEntropy >= 7.25, spliced = variance > 1;
  var localCtl = !invalid && s.localControl;
  var formatHigh = !invalid && (s.localFormat || (s.format >= 4 && s.format * 1024 > 4 * s.total));
  var bidi = !invalid && s.bidi > 0;
  if (!s.total) dossier.push('empty');
  if (hiEntropy) dossier.push('hi-ent');
  if (localHi) dossier.push('local-hi-ent=' + s.peakEntropy.toFixed(2));
  if (spliced) dossier.push('spliced');
  if (nul) dossier.push('nul=' + nul);
  if (controls) dossier.push('invis=' + (controls * 1024 / Math.max(1, s.total)).toFixed(2) + '/kB');
  if (density > 0.01) dossier.push('control-density');
  if (localCtl) dossier.push('local-control');
  if (!invalid && s.format) dossier.push('format-count=' + s.format);
  if (formatHigh) dossier.push('format-density');
  if (bidi) dossier.push('bidi-format=' + s.bidi);
  if (high / Math.max(1, s.total) > 0.35) dossier.push('high-byte');
  if (type === 'TEXT' && encoding !== 'utf8' && encoding !== 'utf8-bom') dossier.push('non-utf8');
  if (type === 'BIN') dossier.push('not-text');
  // Each group contributes only its strongest penalty. Legacy hints alone
  // never yield a candidate; high entropy alone does not make a file binary.
  var score = type === 'BIN' ? 0 : Math.max(0, 100 - (legacy ? 20 : encoding.indexOf('utf16') === 0 ? 10 : 0) -
    (localCtl ? 30 : (controls || bidi || formatHigh) ? 20 : 0) - (hiEntropy || localHi || spliced ? 20 : 0));
  return {
    type: type, encoding: type === 'TEXT' ? encoding : '-', dossier: dossier.length ? dossier.join(',') : '-',
    entropy: entropy.toFixed(2), score: score, flag: type === 'BIN' ? 'DENY' : score >= 85 ? 'TEXT-CANDIDATE' : 'REVIEW'
  };
}

function remember(batch, code) {
  if (!batch.noted[code]) { batch.noted[code] = true; batch.notes.push(code); }
}

function addEntry(batch, path, spec, info) {
  if (batch.entries.length === MAX_FILES) { remember(batch, 'file count limit'); batch.stop = true; return false; }
  batch.entries.push({ path: path, spec: spec, info: info });
  return true;
}

function collect(batch, path, depth) {
  if (batch.stop) return false;
  if (batch.visited === MAX_ENTRIES) { remember(batch, 'directory entry limit'); batch.stop = true; return false; }
  batch.visited++;
  var spec = parsePath(path);
  if (!spec) return addEntry(batch, path, null, stopped('UNSUPPORTED-PATH', 'skipped'));
  var info = inspect(spec);
  if (info.kind !== 'dir') return addEntry(batch, spec.path, spec, info);
  if (depth > MAX_DEPTH) {
    remember(batch, 'directory depth limit');
    return addEntry(batch, spec.path, spec, stopped('DEPTH-LIMIT', 'skipped'));
  }
  try {
    if (!eachChild(spec.path, function (name) { return collect(batch, childPath(spec.path, name), depth + 1); })) return false;
    if (!sameSnapshot(info, inspect(spec))) return addEntry(batch, spec.path, spec, stopped('DIRECTORY-CHANGED', 'error'));
    return true;
  } catch (e) { return addEntry(batch, spec.path, spec, stopped('ENUM-ERROR', 'error')); }
}

function sizeCell(size) { return size === '-' ? '-' : (size / 1024).toFixed(2) + ' KB'; }
function extOf(path) {
  var name = path.substring(path.lastIndexOf(SEP) + 1), dot = name.lastIndexOf('.');
  return dot > 0 && dot + 1 < name.length ? name.substring(dot + 1).toLowerCase() : '-';
}

function partialCoverage(done, size) {
  if (!size || done >= size) return '-';
  return Math.min(99.9, done * 100 / size).toFixed(1) + '%';
}

function denyRow(path, info, size, sample) {
  return [path, extOf(path), '-', sizeCell(size), '-', '-', info.code, '-', sample ? sample.blocks : '-',
    sample ? partialCoverage(sample.total, size) : '-', '-', 'DENY', info.status];
}

function analyze(entry, budget) {
  var path = entry.path, info = entry.info;
  if (info.kind === 'stopped') return denyRow(path, info, '-');
  var size = info.size;
  if (!isFinite(size) || size < 0 || size !== Math.floor(size)) return denyRow(path, stopped('METADATA-ERROR', 'error'), '-');
  if (size > MAX_FILE_BYTES) return denyRow(path, stopped('FILE-BYTE-LIMIT', 'skipped'), size);
  if (size > budget.left) return denyRow(path, stopped('BATCH-BYTE-LIMIT', 'skipped'), size);
  if (!sameSnapshot(info, inspect(entry.spec))) return denyRow(path, stopped('FILE-CHANGED', 'error'), size);
  budget.left -= size; // A failed attempt cannot free budget for additional reads.
  var result = scanFull(entry.spec, info);
  if (result.issue) return denyRow(path, stopped(result.issue, 'error'), size, result.state);
  var m = measure(result.state);
  return [path, extOf(path), result.state.magic, sizeCell(size), m.type, m.encoding, m.dossier, m.entropy, result.state.blocks,
    '100.0%', m.score, m.flag, 'scanned'];
}

// TSV with ASCII-safe metadata; hostile filenames cannot inject rows, ANSI
// controls, or bidi formatting. Escape literal backslashes unambiguously.
function escapedCell(value) {
  return String(value).replace(/[\\\x00-\x1f\x7f-\uffff]/g, function (ch) {
    return ch === '\\' ? '\\\\' : '\\u' + ('0000' + ch.charCodeAt(0).toString(16)).slice(-4);
  });
}

function run(args) {
  if (!args || !args.length) return USAGE;
  var batch = { entries: [], visited: 0, stop: false, notes: [], noted: {} };
  var budget = { left: MAX_BATCH_BYTES }, i, path, row, j;
  var candidate = 0, review = 0, deny = 0, skipped = 0, error = 0;
  var out = ['file\text\tmagic\tsize\ttype\tencoding\tdossier\tentropy\tblocks\tcoverage\tscore\tflag\tstatus'];
  if (args.length > MAX_FILES) remember(batch, 'input path limit');
  for (i = 0; i < Math.min(args.length, MAX_FILES) && !batch.stop; i++) {
    path = String(args[i]);
    if (path.length > MAX_PATH_CHARS) addEntry(batch, '[input ' + (i + 1) + ']', null, stopped('PATH-LENGTH-LIMIT', 'skipped'));
    else collect(batch, path, 0);
  }
  for (i = 0; i < batch.entries.length; i++) {
    row = analyze(batch.entries[i], budget);
    if (row[12] === 'error') error++;
    else if (row[12] === 'skipped') skipped++;
    else if (row[11] === 'TEXT-CANDIDATE') candidate++;
    else if (row[11] === 'REVIEW') review++;
    else deny++;
    for (j = 0; j < row.length; j++) row[j] = escapedCell(row[j]);
    out.push(row.join('\t'));
  }
  out.push('legend: TSV; escaped path metadata; size=KiB (shown as KB); entropy=bits/byte; score=readability, not a safety verdict; magic=first up to 16 raw bytes in hex, not format identification');
  out.push('===== SUMMARY =====');
  out.push('files: ' + batch.entries.length + ' | candidate: ' + candidate + ' | review: ' + review + ' | deny: ' + deny + ' | skipped: ' + skipped + ' | error: ' + error);
  if (batch.notes.length) out.push('note: enumeration truncated (' + batch.notes.join(', ') + ')');
  out.push('batch: ' + (batch.notes.length || skipped || error ? 'incomplete' : 'complete'));
  return out.join('\n');
}

// osascript passes the macOS CLI arguments to run(argv) itself.
if (IS_WINDOWS) {
  var args = [], argIndex;
  for (argIndex = 0; argIndex < Math.min(WScript.Arguments.Length, MAX_FILES + 1); argIndex++) args.push(String(WScript.Arguments(argIndex)));
  WScript.Echo(run(args));
  if (!args.length) WScript.Quit(1);
}
