import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const base = readFileSync('src/styles.css', 'utf8');
const workspace = readFileSync('src/reference-workspace.css', 'utf8');
const shell = base + workspace;

describe('display-only approved blue palette source contract', () => {
  it('owns semantic tokens and removes inherited blue/yellow aliases', () => {
    for (const value of ['--primary: #1b64da', '--ink: #191f28', '--canvas: #f2f4f6', '--selected: #e8f3ff', '--accent: #1b64da', '--line: #e5e8eb']) expect(base).toContain(value);
    expect(shell).not.toMatch(/--(?:blue(?:-dark|-soft)?|yellow|sky)\b/);
    expect(shell).not.toMatch(/(?:color|background):\s*#(?:ffce58|fff3c9|eaf1fb)/i);
    for (const match of shell.matchAll(/box-shadow:\s*([^;]+);/g)) expect(['none', '0 3px 0 #c9e2ff', '0 2px 4px #191f2808', '0 12px 32px #191f281a', '0 4px 0 var(--line)']).toContain(match[1].trim());
    expect(base).toContain("font-family: 'Pretendard Variable'");
  });
  it('keeps authored editable-control boundaries identifiable on white', () => {
    const color = base.match(/--control-line:\s*(#[0-9a-f]{6})/i)?.[1];
    expect(color).toBeDefined();
    const channels = [1, 3, 5].map(i => parseInt(color!.slice(i, i + 2), 16) / 255);
    const linear = channels.map(c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    const luminance = linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722;
    expect(1.05 / (luminance + 0.05)).toBeGreaterThanOrEqual(3);
    expect(base).toContain('border: 1px solid var(--control-line)');
    expect(workspace).toContain('border: 1px solid var(--control-line)');
    expect(workspace).toContain('border: 2px solid #d1d6db');
  });
  it('uses the approved reusable logo and offline licensed font', () => {
    const app = readFileSync('src/App.tsx', 'utf8');
    expect(app.match(/<BrandLogo \/>/g)).toHaveLength(2);
    expect(readFileSync('index.html', 'utf8')).toContain('/assets/brand/clapperboard.svg');
    expect(readFileSync('public/assets/brand/clapperboard.svg', 'utf8')).toContain('M30 59q9 10 18-1');
    expect(readFileSync('public/assets/fonts/pretendard/LICENSE', 'utf8')).toContain('SIL OPEN FONT LICENSE');
    expect(workspace).toContain('.button.primary:hover:not(:disabled), .button.add-button:hover:not(:disabled)');
  });
  it('preserves media overlay colors rather than recoloring user output', () => {
    expect(base).toContain('color: var(--preview-title-color, #243c5e)');
    expect(base).toContain('color: var(--preview-caption-color, white); text-shadow: 0 1px 4px #24304b90');
    expect(workspace).toContain('text-shadow: 0 1px 3px #22222bbb; background: #25253135');
    expect(base).toContain('object-fit: contain; background: #182338');
  });
  it('keeps file drag-over visibly distinct from the neutral drop zone', () => {
    expect(base).toContain('.upload-zone.dragging { background: var(--selected); border-color: var(--accent); }');
  });
  it('preserves semantic error and danger colors', () => {
    expect(base).toContain('color: #96453f; border-color: #edd9d5; background: #fdf5f3');
    expect(base).toContain('background: #a85149; border-color: #a85149');
    expect(base).toContain('background: #94423c; border-color: #94423c');
    expect(base).toContain('background: #faefed; color: #a2645b');
  });
  it('retains readable danger styling during non-hover keyboard activation', () => {
    expect(base).toContain('.button.danger:hover:not(:disabled), .button.danger:active:not(:disabled) { background: #94423c; border-color: #94423c; }');
  });
  it('retains persistent action/status geometry and font family', () => {
    expect(base).toContain("font-family: 'Noto Sans KR Variable', 'Malgun Gothic', sans-serif");
    expect(workspace).toContain('grid-template-rows: auto minmax(0, 1fr) auto');
    expect(workspace).toContain('.preset-save-actions .preset-action-status { position: static;');
    expect(workspace).toContain('.preset-save-actions > .button { min-height: 46px; }');
    expect(workspace).toContain('.preset-controls input[type=\'range\'], .style-fields input[type=\'range\'] { min-height: 44px;');
  });
});
