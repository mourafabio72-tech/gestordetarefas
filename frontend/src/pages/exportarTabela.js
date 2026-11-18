// Exporta uma tabela como imagem (PNG) ou PDF, desenhada num <canvas>, sem
// biblioteca nova (2026-11-18, Acesso da equipe). Recebe as linhas VISÍVEIS:
// quem filtrou a tela exporta o que filtrou.
//
// O PDF é montado à mão: uma página A4 deitada por bloco de linhas, cada uma
// com a imagem JPEG daquela página. Texto não fica selecionável, e para um
// relatório de conferência isso basta.
//
// As cores saem das classes do Tailwind (lidas de um elemento de sonda), e não
// de hex escrito aqui: mudou a paleta no tailwind.config, o arquivo acompanha.

const SONDA = {
  fundo: 'bg-white',
  borda: 'border-gray-200',
  linha: 'border-gray-100',
  texto: 'text-gray-800',
  suave: 'text-gray-500',
  titulo: 'text-primary-800',
  destaque: 'text-red-700',
};

function lerCores() {
  const el = document.createElement('span');
  el.style.position = 'absolute';
  el.style.visibility = 'hidden';
  document.body.appendChild(el);
  const cores = {};
  for (const [nome, classe] of Object.entries(SONDA)) {
    el.className = `${classe} border`;
    const cs = getComputedStyle(el);
    cores[nome] = classe.startsWith('bg-') ? cs.backgroundColor
      : classe.startsWith('border-') ? cs.borderTopColor : cs.color;
  }
  el.remove();
  return cores;
}

const LARGURA = 1120;            // A4 deitado em proporção (1120 x 792)
const ALTURA_PAGINA = 792;
const ESCALA = 2;                // nitidez
const MARGEM = 36;
const TOPO = 112;                // título, subtítulo e cabeçalho das colunas
const RODAPE = 40;
const ALTURA_LINHA = 36;
const FONTE = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';

function cortar(ctx, texto, largura) {
  const t = String(texto ?? '');
  if (ctx.measureText(t).width <= largura) return t;
  let s = t;
  while (s.length > 1 && ctx.measureText(`${s}…`).width > largura) s = s.slice(0, -1);
  return `${s}…`;
}

// colunas: [{ label, peso, centro }]; linhas: [[{ texto, sub, destaque }]]
function desenhar({ titulo, subtitulo, rodape, colunas, linhas, pagina, paginas, altura }) {
  const cores = lerCores();
  const canvas = document.createElement('canvas');
  canvas.width = LARGURA * ESCALA;
  canvas.height = altura * ESCALA;
  const ctx = canvas.getContext('2d');
  ctx.scale(ESCALA, ESCALA);
  ctx.fillStyle = cores.fundo;
  ctx.fillRect(0, 0, LARGURA, altura);

  ctx.fillStyle = cores.titulo;
  ctx.font = `bold 22px ${FONTE}`;
  ctx.fillText(titulo, MARGEM, 46);
  ctx.fillStyle = cores.suave;
  ctx.font = `13px ${FONTE}`;
  ctx.fillText(subtitulo, MARGEM, 68);

  const util = LARGURA - 2 * MARGEM;
  const soma = colunas.reduce((s, c) => s + c.peso, 0);
  let x = MARGEM;
  const xs = colunas.map((c) => { const ini = x; x += (util * c.peso) / soma; return [ini, x - ini]; });

  ctx.font = `600 12px ${FONTE}`;
  colunas.forEach((c, i) => {
    const [cx, cw] = xs[i];
    ctx.fillStyle = cores.suave;
    ctx.textAlign = c.centro ? 'center' : 'left';
    ctx.fillText(c.label, c.centro ? cx + cw / 2 : cx + 6, TOPO - 10);
  });
  ctx.textAlign = 'left';
  ctx.strokeStyle = cores.borda;
  ctx.beginPath(); ctx.moveTo(MARGEM, TOPO); ctx.lineTo(LARGURA - MARGEM, TOPO); ctx.stroke();

  linhas.forEach((cel, r) => {
    const y = TOPO + r * ALTURA_LINHA;
    cel.forEach((c, i) => {
      const [cx, cw] = xs[i];
      const centro = colunas[i].centro;
      ctx.textAlign = centro ? 'center' : 'left';
      const px = centro ? cx + cw / 2 : cx + 6;
      ctx.fillStyle = c.destaque ? cores.destaque : cores.texto;
      ctx.font = `${c.destaque ? '600 ' : ''}13px ${FONTE}`;
      if (c.sub) {
        ctx.fillText(cortar(ctx, c.texto, cw - 12), px, y + 16);
        ctx.fillStyle = cores.suave;
        ctx.font = `11px ${FONTE}`;
        ctx.fillText(cortar(ctx, c.sub, cw - 12), px, y + 30);
      } else {
        ctx.fillText(cortar(ctx, c.texto, cw - 12), px, y + 23);
      }
    });
    ctx.textAlign = 'left';
    ctx.strokeStyle = cores.linha;
    ctx.beginPath(); ctx.moveTo(MARGEM, y + ALTURA_LINHA); ctx.lineTo(LARGURA - MARGEM, y + ALTURA_LINHA); ctx.stroke();
  });

  ctx.fillStyle = cores.suave;
  ctx.font = `11px ${FONTE}`;
  ctx.fillText(cortar(ctx, rodape, util - 120), MARGEM, altura - 16);
  if (paginas > 1) {
    ctx.textAlign = 'right';
    ctx.fillText(`Página ${pagina} de ${paginas}`, LARGURA - MARGEM, altura - 16);
  }
  return canvas;
}

function baixar(blob, nome) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = nome; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Imagem: uma só, da altura que as linhas pedirem.
export function exportarImagem(opts, nome) {
  const altura = TOPO + Math.max(opts.linhas.length, 1) * ALTURA_LINHA + RODAPE + 8;
  const canvas = desenhar({ ...opts, pagina: 1, paginas: 1, altura });
  canvas.toBlob((b) => baixar(b, nome), 'image/png');
}

// PDF: A4 deitado, quantas páginas as linhas pedirem.
export function exportarPdf(opts, nome) {
  const porPagina = Math.floor((ALTURA_PAGINA - TOPO - RODAPE - 8) / ALTURA_LINHA);
  const blocos = [];
  for (let i = 0; i < Math.max(opts.linhas.length, 1); i += porPagina) {
    blocos.push(opts.linhas.slice(i, i + porPagina));
  }
  const jpegs = blocos.map((linhas, i) => {
    const c = desenhar({ ...opts, linhas, pagina: i + 1, paginas: blocos.length, altura: ALTURA_PAGINA });
    const bin = atob(c.toDataURL('image/jpeg', 0.92).split(',')[1]);
    const bytes = new Uint8Array(bin.length);
    for (let k = 0; k < bin.length; k += 1) bytes[k] = bin.charCodeAt(k);
    return { bytes, w: c.width, h: c.height };
  });
  baixar(new Blob([montarPdf(jpegs)], { type: 'application/pdf' }), nome);
}

// PDF mínimo: catálogo, árvore de páginas e, por página, a página, o conteúdo
// e a imagem (DCTDecode = o JPEG cru). Os offsets do xref contam bytes.
function montarPdf(jpegs) {
  const W = 842; const H = 595;                    // A4 deitado, em pontos
  const enc = new TextEncoder();
  const partes = []; const offsets = []; let tam = 0;
  const poe = (p) => { const b = typeof p === 'string' ? enc.encode(p) : p; partes.push(b); tam += b.length; };
  const objeto = (n, corpo) => { offsets[n] = tam; poe(`${n} 0 obj\n`); corpo(); poe('\nendobj\n'); };

  poe('%PDF-1.4\n');
  const kids = jpegs.map((_, i) => `${3 + i * 3} 0 R`).join(' ');
  objeto(1, () => poe('<< /Type /Catalog /Pages 2 0 R >>'));
  objeto(2, () => poe(`<< /Type /Pages /Kids [${kids}] /Count ${jpegs.length} >>`));
  jpegs.forEach((img, i) => {
    const pag = 3 + i * 3; const cont = pag + 1; const im = pag + 2;
    const fluxo = `q ${W} 0 0 ${H} 0 0 cm /Im0 Do Q`;
    objeto(pag, () => poe(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${W} ${H}] `
      + `/Resources << /XObject << /Im0 ${im} 0 R >> >> /Contents ${cont} 0 R >>`));
    objeto(cont, () => poe(`<< /Length ${fluxo.length} >>\nstream\n${fluxo}\nendstream`));
    objeto(im, () => {
      poe(`<< /Type /XObject /Subtype /Image /Width ${img.w} /Height ${img.h} /ColorSpace /DeviceRGB `
        + `/BitsPerComponent 8 /Filter /DCTDecode /Length ${img.bytes.length} >>\nstream\n`);
      poe(img.bytes);
      poe('\nendstream');
    });
  });
  const total = 3 + jpegs.length * 3;
  const xref = tam;
  let tabela = `xref\n0 ${total}\n0000000000 65535 f \n`;
  for (let n = 1; n < total; n += 1) tabela += `${String(offsets[n]).padStart(10, '0')} 00000 n \n`;
  poe(tabela);
  poe(`trailer\n<< /Size ${total} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`);
  return new Blob(partes);
}
