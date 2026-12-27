import fs from 'node:fs/promises';
import path from 'node:path';
import { Workbook, SpreadsheetFile } from '@oai/artifact-tool';

const [recordsPath, outputPath, previewDir] = process.argv.slice(2);
if (!recordsPath || !outputPath || !previewDir) throw new Error('Usage: review_workbook.mjs RECORDS OUTPUT_XLSX PREVIEW_DIR');
await fs.access(outputPath).then(() => { throw new Error('Refusing to overwrite an existing workbook'); }, e => { if (e.code !== 'ENOENT') throw e; });
const records = JSON.parse(await fs.readFile(recordsPath, 'utf8'));
if (!Array.isArray(records)) throw new Error('records must be an array');
const header = ['客户名字','客户原评价','拟回复内容','用户评分','评价日期','门店名称','企业名称','渠道','回复状态'];
const reply = r => r.sheetStatus === '新生成待审核' ? r.draftReply : r.sheetStatus === '已回复' ? r.merchantReply : null;
const rows = records.map(r => {
  for (const key of ['reviewerName','storeName','enterpriseName','source','sheetStatus']) if (typeof r[key] !== 'string' || !r[key].trim()) throw new Error(`Missing ${key}`);
  if (r.sheetStatus === '新生成待审核' && (!r.content?.trim() || !r.draftReply?.trim())) throw new Error('Draft lacks content/reply');
  if (r.sheetStatus === '已回复' && !r.merchantReply?.trim()) throw new Error('Replied row lacks complete reply');
  const score = r.scores?.['总评'] ?? null;
  if (score !== null && (typeof score !== 'number' || !Number.isFinite(score))) throw new Error('Score must be a finite number');
  let date = `待核对：${r.rawReviewedAt || '来源未显示时间'}`;
  if (r.reviewedAt) {
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00$/.test(r.reviewedAt)) throw new Error('Expected canonical Beijing timestamp');
    date = new Date(r.reviewedAt.slice(0,19) + 'Z');
    if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0,19) !== r.reviewedAt.slice(0,19)) throw new Error('Invalid date');
    // Native Excel serial dates avoid sub-millisecond drift in the Date export path.
    date = date.getTime() / 86400000 + 25569;
  }
  return [r.reviewerName,r.content ?? null,reply(r) ?? null,score,date,r.storeName,r.enterpriseName,r.source,r.sheetStatus];
});
const wb = Workbook.create(), sheet = wb.worksheets.add('评价审阅表'), last = rows.length + 1;
const literal = value => typeof value === 'string' && value.startsWith('=') ? "'" + value : value;
const widths = [15,42,49,13,32,20,20,13,25];
const lines = (value, width) => String(value ?? '').split('\n').reduce((sum, line) => {
  const units = [...line].reduce((n,c) => n + (c.codePointAt(0) > 255 ? 2 : 1), 0);
  return sum + Math.max(1, Math.ceil(units / (width - 3)));
}, 0);
// Keep short records compact. Widen just the affected text column when a
// long review would exceed Excel's maximum row height.
for (const row of rows) {
  for (const j of [1,2]) {
    while (widths[j] < 100 && lines(row[j],widths[j]) > 23) widths[j] += 8;
  }
}
const fullTextRows = [];
function writeRange(target, heading, end) {
  const body = rows.slice(heading - 1, end - 1);
  const area = target.getRange(`A${heading}:I${end}`);
  area.values = [header,...body.map(row => row.map(literal))];
  target.showGridLines = false;
  area.format = {font:{name:'Arial',size:11,color:'#242421'},verticalAlignment:'center',wrapText:true};
  widths.forEach((width,i) => { area.getColumn(i).format.columnWidth = width; });
  area.getRow(0).format = {fill:'#BE3E06',font:{name:'Arial',size:11,bold:true,color:'#FFFFFF'},rowHeight:30,horizontalAlignment:'center',verticalAlignment:'center'};
  if (!body.length) return;
  const scores = target.getRange(`D${heading+1}:D${end}`);
  scores.setNumberFormat('General');
  scores.format.horizontalAlignment = 'center';
  const dates = target.getRange(`E${heading+1}:E${end}`);
  dates.setNumberFormat('yyyy-mm-dd"T"hh:mm:ss"+08:00"');
  dates.format.horizontalAlignment = 'center';
  target.getRange(`H${heading+1}:I${end}`).format.horizontalAlignment = 'center';
  body.forEach((row,i) => {
    const n = heading + 1 + i;
    const lineCount = Math.max(...row.map((v,j) => lines(v,widths[j])));
    if (lineCount > 23 && target === sheet) fullTextRows.push(n);
    const format = area.getRow(i+1).format;
    format.rowHeight = Math.min(409, Math.max(36, 17*lineCount + 10));
    if (n % 2 === 0) format.fill = '#FFF6ED';
    const status = row[8];
    const draft = status === '新生成待审核';
    const check = status.endsWith('待核对');
    const state = target.getRange(`I${n}`).format;
    if (draft || check || status === '已回复') {
      state.fill = check ? '#FDECEF' : draft ? '#FFF3D5' : '#E3F6ED';
      state.font = {bold:true,color:check ? '#BA2038' : draft ? '#8B5300' : '#10734D'};
    }
    // The status column may be off screen while proofreading the two texts.
    if (draft) target.getRange(`C${n}`).format.fill = '#FFF3D5';
    if (typeof row[4] === 'string') target.getRange(`E${n}`).format.font.color = '#BA2038';
  });
}
writeRange(sheet,1,last);
sheet.freezePanes.freezeRows(1); sheet.freezePanes.freezeColumns(1);
if (rows.length) {
  const table = sheet.tables.add(`A1:I${last}`,true,'ReviewTable');
  table.style = 'TableStyleLight1';
  table.showBandedRows = false;
  table.showFilterButton = true;
}
wb.recalculate();
await fs.mkdir(previewDir,{recursive:true});
const check = await wb.inspect({kind:'table',range:`评价审阅表!A1:I${last}`,include:'values,formulas',tableMaxRows:3,tableMaxCols:9,maxChars:1800});
await fs.writeFile(path.join(previewDir,'inspect.ndjson'),check.ndjson);
for (let first=1;first<=last;first+=10) {
  // Repeat column labels on later images without changing Excel row numbers or
  // inserting any labels among the records used for approval.
  const heading = first === 1 ? 1 : first - 1;
  const end = Math.min(first + 9,last);
  const preview = first === 1 ? wb : Workbook.create();
  if (preview !== wb) writeRange(preview.worksheets.add(sheet.name),heading,end);
  const blob=await preview.render({sheetName:sheet.name,range:`A${heading}:I${end}`,scale:1,format:'png'});
  await fs.writeFile(path.join(previewDir,`preview-${first}.png`),new Uint8Array(await blob.arrayBuffer()));
}
await fs.mkdir(path.dirname(outputPath),{recursive:true});
await (await SpreadsheetFile.exportXlsx(wb)).save(outputPath);
if (fullTextRows.length) console.warn(`第 ${fullTextRows.join('、')} 行较长，请在 Excel 编辑栏核对全文。`);
console.log(JSON.stringify({workbook:outputPath,rows:records.length,previewDir}));
