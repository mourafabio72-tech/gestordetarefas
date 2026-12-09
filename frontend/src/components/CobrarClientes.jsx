import { useEffect, useState } from 'react';
import { cobrancaAPI } from '../services/api';
import { mensagemDeErro } from '../services/erroApi';
import { Mail, X } from 'lucide-react';

// Cobrança por e-mail ao cliente do documento que falta. Mostra antes de
// enviar, empresa por empresa, quem recebe e o que vai na lista: é e-mail para
// cliente real, e a conferência é a única trava entre o clique e a caixa dele.
const COMP = /^\d{2}\/\d{4}$/;
// "08/12 às 17:43", no fuso do navegador (o servidor manda com fuso).
const quando = (iso) => {
  const d = new Date(iso);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getDate())}/${p(d.getMonth() + 1)} às ${p(d.getHours())}:${p(d.getMinutes())}`;
};
const dataBR = (d) => (d ? d.split('-').reverse().slice(0, 2).join('/') : '');

export default function CobrarClientes({ aberto, onFechar, competencia = '' }) {
  const [linhas, setLinhas] = useState(null);
  const [marcadas, setMarcadas] = useState(new Set());
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState(null);
  const [resultado, setResultado] = useState(null);
  const [busca, setBusca] = useState('');
  // todas | nao (ainda não cobradas) | sim (já cobradas: revisar e cobrar de novo)
  const [filtroCob, setFiltroCob] = useState('todas');
  // Obrigações que entram no e-mail. Começa pela marcação gravada nelas.
  const [obrigOk, setObrigOk] = useState(new Set());
  // Todas as obrigações do setor Cliente, inclusive as sem pendência (com o motivo).
  const [catalogo, setCatalogo] = useState([]);
  const compValida = COMP.test((competencia || '').trim());

  // Recarrega as pendências. Depois de um envio, mantém a escolha de
  // obrigações e mostra quem acabou de ser cobrado.
  const carregar = (manterObrig = false) => cobrancaAPI.previa(compValida ? competencia : undefined)
    .then(({ data }) => {
      setLinhas(data);
      if (manterObrig) return;
      const ok = new Set();
      data.forEach((l) => l.tarefas.forEach((t) => t.cobrar && ok.add(t.obrigacao_id)));
      setObrigOk(ok);
    })
    .catch((e) => setErro(mensagemDeErro(e, 'Não foi possível carregar as pendências')));

  useEffect(() => {
    if (!aberto) return;
    setLinhas(null); setErro(null); setResultado(null); setBusca(''); setFiltroCob('todas');
    // Nada marcado ao abrir: é e-mail para cliente real, e quem cobra duas
    // empresas não deve ter de desmarcar quarenta.
    setMarcadas(new Set());
    carregar();
    setCatalogo([]);
    cobrancaAPI.obrigacoes(compValida ? competencia : undefined)
      .then(({ data }) => setCatalogo(data))
      .catch(() => setCatalogo([]));
  }, [aberto, competencia]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (!aberto) return null;

  // Obrigações presentes nas pendências, com quantas tarefas cada uma tem.
  const obrigacoes = [];
  const porId = {};
  (linhas || []).forEach((l) => l.tarefas.forEach((t) => {
    if (!porId[t.obrigacao_id]) {
      porId[t.obrigacao_id] = { id: t.obrigacao_id, nome: t.nome, n: 0 };
      obrigacoes.push(porId[t.obrigacao_id]);
    }
    porId[t.obrigacao_id].n += 1;
  }));
  obrigacoes.sort((a, b) => a.nome.localeCompare(b.nome));
  const alternarObrig = (id) => {
    const n = new Set(obrigOk);
    n.has(id) ? n.delete(id) : n.add(id);
    setObrigOk(n);
  };

  const termo = busca.trim().toLowerCase();
  // Cada empresa só com as tarefas das obrigações marcadas; sem nenhuma, some.
  const visiveis = (linhas || [])
    .map((l) => ({ ...l, tarefas: l.tarefas.filter((t) => obrigOk.has(t.obrigacao_id)) }))
    .filter((l) => l.tarefas.length && (!termo || l.empresa.toLowerCase().includes(termo)))
    .filter((l) => filtroCob === 'todas' || (filtroCob === 'sim' ? !!l.ultima_cobranca : !l.ultima_cobranca));
  const visiveisIds = new Set(visiveis.map((l) => l.empresa_id));
  const marcaveis = visiveis.filter((l) => l.emails.length).map((l) => l.empresa_id);
  const aEnviar = [...marcadas].filter((id) => visiveisIds.has(id));
  const marcarTodas = (sim) => {
    const n = new Set(marcadas);
    marcaveis.forEach((id) => (sim ? n.add(id) : n.delete(id)));
    setMarcadas(n);
  };

  const alternar = (id) => {
    const n = new Set(marcadas);
    n.has(id) ? n.delete(id) : n.add(id);
    setMarcadas(n);
  };

  const enviar = async () => {
    setEnviando(true); setErro(null);
    try {
      const { data } = await cobrancaAPI.enviar(aEnviar, compValida ? competencia.trim() : null,
        [...obrigOk], obrigacoes.map((o) => o.id));
      setResultado(data);
      // Libera um novo envio: desmarca quem já foi e atualiza o "cobrada em".
      setMarcadas(new Set());
      carregar(true);
    } catch (e) {
      setErro(mensagemDeErro(e, 'Não foi possível enviar a cobrança'));
    } finally {
      setEnviando(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4" onClick={onFechar}>
      <div className="bg-white rounded-xl w-full max-w-3xl max-h-[85vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="p-4 border-b border-gray-200 flex items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-semibold">Cobrar clientes por e-mail</h2>
            <p className="text-sm text-gray-500 mt-1">
              Um e-mail por empresa, com cada documento que falta e o link de envio dele.
              Vai para os e-mails do cadastro da empresa e dos usuários-cliente dela.
            </p>
            <p className="text-sm mt-1 font-medium text-gray-700">
              {compValida
                ? `Só a competência ${competencia.trim()} (filtro do Painel).`
                : 'Todas as competências em aberto. Para cobrar um mês só, preencha a Competência no filtro do Painel.'}
            </p>
          </div>
          <button onClick={onFechar} className="text-gray-400 hover:text-gray-600" aria-label="Fechar"><X size={20} /></button>
        </div>

        <div className="p-4 overflow-y-auto flex-1">
          {erro && <div className="mb-3 px-4 py-3 rounded-lg text-sm bg-red-50 text-red-700">{erro}</div>}
          {resultado && (
            <div className={`mb-3 px-4 py-3 rounded-lg text-sm ${resultado.enviados
              ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'}`}>
              {resultado.enviados} e-mail(s) enviado(s).
              {resultado.falhas.length > 0 && (
                <span className="block text-red-700 mt-1">
                  Não saiu: {resultado.falhas.map((f) => `${f.empresa} (${f.motivo})`).join('; ')}.
                </span>
              )}
            </div>
          )}
          {!linhas && !erro && <p className="text-sm text-gray-500">Carregando…</p>}
          {linhas && linhas.length === 0 && (
            <p className="text-sm text-gray-500">Nenhum documento aguardando cliente no seu alcance.</p>
          )}
          {(obrigacoes.length > 0 || catalogo.length > 0) && (
            <div className="mb-4 p-3 rounded-lg border border-gray-200 bg-gray-50">
              <p className="text-sm font-medium text-gray-700">Obrigações que o cliente envia (setor Cliente)</p>
              <p className="text-xs text-gray-500 mb-2">
                Desmarque o que não quer pedir agora. A escolha fica gravada na obrigação e vale para a
                próxima cobrança e para a régua. Em cinza, as que não têm nada a cobrar, com o motivo.
              </p>
              <div className="grid sm:grid-cols-2 gap-x-4 gap-y-1">
                {obrigacoes.map((o) => (
                  <label key={o.id} className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                    <input type="checkbox" className="h-4 w-4" checked={obrigOk.has(o.id)}
                      onChange={() => alternarObrig(o.id)} />
                    <span className="truncate" title={o.nome}>{o.nome}</span>
                    <span className="text-xs text-gray-400">({o.n})</span>
                  </label>
                ))}
              </div>
              {catalogo.filter((c) => !porId[c.id]).length > 0 && (
                <ul className="mt-2 pt-2 border-t border-gray-200 space-y-0.5">
                  {catalogo.filter((c) => !porId[c.id]).map((c) => (
                    <li key={c.id} className="text-sm text-gray-400 flex flex-wrap gap-x-2">
                      <span className="truncate" title={c.nome}>{c.nome}</span>
                      <span className="text-xs">({c.motivo || 'sem pendência no seu alcance'})</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {linhas && linhas.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 mb-3">
              <input value={busca} onChange={(e) => setBusca(e.target.value)} className="input-field flex-1 min-w-[180px]"
                placeholder="Buscar empresa pelo nome" aria-label="Buscar empresa" />
              <select value={filtroCob} onChange={(e) => setFiltroCob(e.target.value)}
                className="input-field w-auto text-sm" aria-label="Filtrar por cobrança">
                <option value="todas">Todas</option>
                <option value="nao">Ainda não cobradas</option>
                <option value="sim">Já cobradas</option>
              </select>
              <button type="button" onClick={() => marcarTodas(true)} className="btn-secondary text-sm">Marcar todas</button>
              <button type="button" onClick={() => marcarTodas(false)} className="btn-secondary text-sm">Desmarcar todas</button>
            </div>
          )}
          {linhas && linhas.length > 0 && (
            <table className="table-app">
              <thead>
                <tr className="border-b border-gray-200 text-left text-gray-500">
                  <th className="w-8"></th><th>Empresa</th><th>Pendências</th><th>Vai para</th>
                </tr>
              </thead>
              <tbody>
                {visiveis.map((l) => {
                  const semEmail = l.emails.length === 0;
                  return (
                    <tr key={l.empresa_id} className="border-b border-gray-100 align-top">
                      <td className="py-2">
                        <input type="checkbox" className="h-4 w-4" disabled={semEmail}
                          checked={marcadas.has(l.empresa_id)} onChange={() => alternar(l.empresa_id)}
                          aria-label={`Cobrar ${l.empresa}`} />
                      </td>
                      <td className="py-2">
                        <span className="font-medium text-gray-800">{l.empresa}</span>
                        {l.ultima_cobranca && (
                          <span className={`inline-block mt-1 text-xs px-2 py-0.5 rounded ${l.cobrada_hoje
                            ? 'bg-amber-50 text-amber-800' : 'bg-gray-100 text-gray-700'}`}
                            title="Último e-mail de cobrança enviado a esta empresa">
                            Enviado em {quando(l.ultima_cobranca)}{l.cobrancas > 1 ? ` · ${l.cobrancas}x` : ''}
                          </span>
                        )}
                      </td>
                      <td className="py-2 text-xs text-gray-600">
                        {l.tarefas.map((t) => (
                          <span key={t.id} className="block">
                            {t.nome} ({t.competencia}){t.prazo ? `, até ${dataBR(t.prazo)}` : ''}
                            {t.cobrancas > 0 ? `, cobrada ${t.cobrancas}x` : ''}
                          </span>
                        ))}
                      </td>
                      <td className="py-2 text-xs text-gray-600">
                        {semEmail
                          ? <span className="text-red-700">Sem e-mail no cadastro</span>
                          : l.emails.map((e) => <span key={e} className="block">{e}</span>)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        <div className="p-4 border-t border-gray-200 flex justify-end gap-2">
          <button onClick={onFechar} className="btn-secondary">Fechar</button>
          <button onClick={enviar} disabled={enviando || aEnviar.length === 0}
            className="btn-primary flex items-center gap-2 disabled:opacity-50">
            <Mail size={16} />
            {enviando ? 'Enviando…' : `Enviar para ${aEnviar.length} empresa(s)`}
          </button>
        </div>
      </div>
    </div>
  );
}
