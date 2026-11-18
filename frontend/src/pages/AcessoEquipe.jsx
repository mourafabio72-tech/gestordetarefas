import { useState, useEffect, useMemo, useRef } from 'react';
import { usuariosAPI } from '../services/api';
import { mensagemDeErro } from '../services/erroApi';
import { LogIn, Loader2, Menu, ChevronUp, ChevronDown } from 'lucide-react';
import { exportarImagem, exportarPdf } from './exportarTabela';

// Acesso da equipe (2026-11-18): quem não entra no Tareffas e tem tarefa
// parada. A última entrada vem de `usuarios.ultimo_acesso`, que não se apaga;
// antes dela só havia o rastro de 30 dias de `login_tentativas`, e é dele que
// sai o "registro desde" do rodapé.

const COLUNAS = [
  { key: 'nome', label: 'Colaborador' },
  { key: 'setor', label: 'Setor' },
  { key: 'ultimo_acesso', label: 'Último acesso' },
  { key: 'abertas', label: 'Abertas', numero: true },
  { key: 'atrasadas', label: 'Atrasadas', numero: true },
  { key: 'prazo_mais_antigo', label: 'Prazo mais antigo' },
];

const dataBr = (iso) => (iso ? new Date(iso).toLocaleDateString('pt-BR', { timeZone: 'America/Sao_Paulo' }) : '');
const prazoBr = (iso) => (iso ? iso.split('-').reverse().join('/') : '');

function diasDesde(iso) {
  if (!iso) return null;
  return Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
}

// O texto da coluna Último acesso, o mesmo na tela, no filtro e no CSV.
function textoAcesso(l, desde) {
  if (l.convite_pendente) return 'Nunca entrou (convite pendente)';
  if (!l.ultimo_acesso) return desde ? `Sem entrada desde ${prazoBr(desde)}` : 'Sem entrada registrada';
  const d = diasDesde(l.ultimo_acesso);
  const quando = d === 0 ? 'hoje' : d === 1 ? 'ontem' : `há ${d} dias`;
  return `${dataBr(l.ultimo_acesso)} (${quando})`;
}

const semAcento = (s) => String(s ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

export default function AcessoEquipe() {
  const [dados, setDados] = useState(null);
  const [erro, setErro] = useState('');
  const [busca, setBusca] = useState('');
  const [soPendencia, setSoPendencia] = useState(false);
  const [ordem, setOrdem] = useState(null);           // { key, asc } ou null = ordem do servidor
  const [menu, setMenu] = useState(false);
  const [filtros, setFiltros] = useState({});
  const menuRef = useRef(null);

  useEffect(() => {
    usuariosAPI.acesso()
      .then((r) => setDados(r.data))
      .catch((e) => setErro(mensagemDeErro(e, 'Não foi possível carregar o relatório.')));
  }, []);

  useEffect(() => {
    if (!menu) return undefined;
    const fora = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) setMenu(false); };
    document.addEventListener('mousedown', fora);
    return () => document.removeEventListener('mousedown', fora);
  }, [menu]);

  const desde = dados?.registro_desde;
  const texto = (l, key) => (key === 'ultimo_acesso' ? textoAcesso(l, desde)
    : key === 'prazo_mais_antigo' ? prazoBr(l.prazo_mais_antigo) : String(l[key] ?? ''));

  const lista = useMemo(() => {
    let l = dados?.usuarios || [];
    if (soPendencia) l = l.filter((x) => x.abertas > 0);
    const q = semAcento(busca.trim());
    if (q) l = l.filter((x) => semAcento(`${x.nome} ${x.email} ${x.setor}`).includes(q));
    for (const [key, v] of Object.entries(filtros)) {
      const f = semAcento(v.trim());
      if (f) l = l.filter((x) => semAcento(texto(x, key)).includes(f));
    }
    if (ordem) {
      const col = COLUNAS.find((c) => c.key === ordem.key);
      l = [...l].sort((a, b) => {
        // Data e prazo ordenam pelo valor cru; vazio (nunca entrou) fica no começo do crescente.
        const va = col.numero ? a[ordem.key] : (a[ordem.key] ?? '');
        const vb = col.numero ? b[ordem.key] : (b[ordem.key] ?? '');
        const r = col.numero ? va - vb : semAcento(va).localeCompare(semAcento(vb));
        return ordem.asc ? r : -r;
      });
    }
    return l;
  }, [dados, busca, soPendencia, filtros, ordem]);   // eslint-disable-line react-hooks/exhaustive-deps

  const ordenar = (key) => setOrdem((o) => (o?.key === key ? { key, asc: !o.asc } : { key, asc: true }));

  const exportarCsv = () => {
    setMenu(false);
    const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const linhas = [['Colaborador', 'E-mail', 'Setor', 'Último acesso', 'Abertas', 'Atrasadas', 'Prazo mais antigo']]
      .concat(lista.map((l) => [l.nome, l.email, l.setor, textoAcesso(l, desde), l.abertas, l.atrasadas,
        prazoBr(l.prazo_mais_antigo)]));
    const csv = '﻿' + linhas.map((r) => r.map(esc).join(';')).join('\r\n');   // BOM: Excel abre com acento certo
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url; a.download = `acesso_equipe_${new Date().toISOString().slice(0, 10)}.csv`; a.click();
    URL.revokeObjectURL(url);
  };

  // PDF e imagem saem das mesmas linhas visíveis do CSV, desenhadas como a tela.
  const desenho = () => {
    const hoje = new Date();
    const filtrado = lista.length === total ? `${total} pessoa(s)` : `${lista.length} de ${total} pessoa(s), com filtro`;
    return {
      titulo: 'Acesso da equipe',
      subtitulo: `${filtrado}. Gerado em ${hoje.toLocaleDateString('pt-BR')} às ${hoje.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}.`,
      rodape: desde ? `Tareffas. O registro de entrada começa em ${prazoBr(desde)}.` : 'Tareffas.',
      colunas: [
        { label: 'Colaborador', peso: 3 }, { label: 'Setor', peso: 1.4 }, { label: 'Último acesso', peso: 2.8 },
        { label: 'Abertas', peso: 0.9, centro: true }, { label: 'Atrasadas', peso: 0.9, centro: true },
        { label: 'Prazo mais antigo', peso: 1.3 },
      ],
      linhas: lista.map((l) => {
        const d = diasDesde(l.ultimo_acesso);
        return [
          { texto: l.nome, sub: l.email },
          { texto: l.setor || '-' },
          { texto: textoAcesso(l, desde), destaque: l.convite_pendente || !l.ultimo_acesso || d >= 7 },
          { texto: String(l.abertas) },
          { texto: String(l.atrasadas), destaque: l.atrasadas > 0 },
          { texto: prazoBr(l.prazo_mais_antigo) || '-' },
        ];
      }),
    };
  };
  const nomeArquivo = (ext) => `acesso_equipe_${new Date().toISOString().slice(0, 10)}.${ext}`;
  const baixarPdf = () => { setMenu(false); exportarPdf(desenho(), nomeArquivo('pdf')); };
  const baixarImagem = () => { setMenu(false); exportarImagem(desenho(), nomeArquivo('png')); };

  const temFiltro = Object.values(filtros).some((v) => v.trim());
  const limparFiltros = () => { setMenu(false); setFiltros({}); };

  const total = dados?.usuarios?.length || 0;

  return (
    <div>
      <div className="flex items-center gap-2 mb-2">
        <LogIn className="text-primary-700" />
        <h1 className="text-2xl font-bold text-gray-800">Acesso da equipe</h1>
      </div>
      <p className="text-sm text-gray-600 mb-4">
        Quando cada pessoa entrou no Tareffas pela última vez, pela senha ou pelo card do Hub, e quantas
        tarefas ela tem em aberto. Quem nunca entrou aparece primeiro.
      </p>

      <div className="card mb-4 flex flex-wrap items-center gap-4">
        <input className="input-field flex-1 min-w-[220px]" placeholder="Buscar por nome, e-mail ou setor"
          value={busca} onChange={(e) => setBusca(e.target.value)} />
        <label className="flex items-center gap-2 text-sm text-gray-700 whitespace-nowrap">
          <input type="checkbox" checked={soPendencia} onChange={(e) => setSoPendencia(e.target.checked)} />
          Só quem tem tarefa aberta
        </label>
      </div>

      <div className="card">
        <div className="flex items-center gap-2 mb-3">
          <h2 className="font-semibold text-gray-800">Equipe</h2>
          {dados && (
            <span className="text-sm text-gray-500">
              {lista.length === total ? `${total} pessoa(s)` : `${lista.length} de ${total}`}
            </span>
          )}
          <div className="ml-auto relative" ref={menuRef}>
            <button onClick={() => setMenu(!menu)} title="Ferramentas da tabela"
              className="w-8 h-8 grid place-items-center rounded border border-gray-200 text-gray-500
                         hover:border-primary-600 hover:text-primary-700">
              <Menu size={18} />
            </button>
            {menu && (
              <div className="absolute right-0 top-full mt-1.5 min-w-[200px] bg-white border border-gray-200
                              rounded-lg shadow-md z-50 py-1 text-sm">
                <button onClick={limparFiltros} disabled={!temFiltro}
                  className="w-full text-left px-3.5 py-2 hover:bg-gray-50 text-gray-700
                             disabled:text-gray-400 disabled:hover:bg-transparent">
                  Limpar filtros das colunas
                </button>
                <div className="h-px bg-gray-200 my-1" />
                <button onClick={exportarCsv} disabled={!dados}
                  className="w-full text-left px-3.5 py-2 hover:bg-gray-50 text-gray-700">
                  Exportar CSV
                </button>
                <button onClick={baixarPdf} disabled={!dados}
                  className="w-full text-left px-3.5 py-2 hover:bg-gray-50 text-gray-700">
                  Exportar PDF
                </button>
                <button onClick={baixarImagem} disabled={!dados}
                  className="w-full text-left px-3.5 py-2 hover:bg-gray-50 text-gray-700">
                  Exportar imagem
                </button>
              </div>
            )}
          </div>
        </div>

        {erro && <p className="text-sm text-red-600">{erro}</p>}
        {!erro && !dados && (
          <p className="flex items-center gap-2 text-sm text-gray-500">
            <Loader2 size={15} className="animate-spin" /> Carregando…
          </p>
        )}
        {dados && (total === 0 ? (
          <p className="text-gray-500 text-center py-8">Ninguém nesta situação.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="table-app">
              <thead>
                <tr className="text-left text-gray-500 border-b border-gray-200">
                  {COLUNAS.map((c) => (
                    <th key={c.key} onClick={() => ordenar(c.key)}
                      className={`pr-3 font-medium cursor-pointer select-none whitespace-nowrap
                                  ${c.numero ? 'text-center' : ''}`}>
                      <span className="inline-flex items-center gap-1">
                        {c.label}
                        {ordem?.key === c.key && (ordem.asc ? <ChevronUp size={13} /> : <ChevronDown size={13} />)}
                      </span>
                    </th>
                  ))}
                </tr>
                {/* Filtro por coluna sempre aberto nesta tela, por decisão do Fábio
                    (2026-11-18): o padrão da vault liga pelo menu, e escondido ele não
                    foi achado. As exportações seguem o que estiver filtrado. */}
                <tr className="border-b border-gray-200">
                  {COLUNAS.map((c) => (
                    <th key={c.key} className="pr-3 pb-2 font-normal">
                      <input className="input-field !py-1 !text-xs" placeholder="contém"
                        aria-label={`Filtrar ${c.label}`}
                        value={filtros[c.key] || ''}
                        onChange={(e) => setFiltros({ ...filtros, [c.key]: e.target.value })} />
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {lista.length === 0 && (
                  <tr><td colSpan={COLUNAS.length} className="text-gray-500 text-center py-6">
                    Ninguém com estes filtros.
                  </td></tr>
                )}
                {lista.map((l) => {
                  const d = diasDesde(l.ultimo_acesso);
                  // Sem entrar há 7 dias ou mais, ou nunca: o texto do acesso fica em destaque.
                  const parado = l.convite_pendente || !l.ultimo_acesso || d >= 7;
                  return (
                    <tr key={l.id} className="border-b border-gray-100">
                      <td className="pr-3 text-gray-800">
                        <span className="block">{l.nome}</span>
                        <span className="block text-xs text-gray-500">{l.email}</span>
                      </td>
                      <td className="pr-3 text-gray-600">{l.setor || '-'}</td>
                      <td className={`pr-3 whitespace-nowrap ${parado ? 'text-red-700 font-medium' : 'text-gray-600'}`}>
                        {textoAcesso(l, desde)}
                      </td>
                      <td className="pr-3 text-gray-600 text-center">{l.abertas}</td>
                      <td className={`pr-3 text-center ${l.atrasadas ? 'text-red-700 font-medium' : 'text-gray-600'}`}>
                        {l.atrasadas}
                      </td>
                      <td className="pr-3 text-gray-600 whitespace-nowrap">{prazoBr(l.prazo_mais_antigo) || '-'}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ))}
        {dados && desde && (
          <p className="text-xs text-gray-500 mt-3">
            O registro de entrada começa em {prazoBr(desde)}: quem entrou só antes disso aparece como
            sem entrada até voltar a entrar.
          </p>
        )}
      </div>
    </div>
  );
}
