import { useEffect, useState } from 'react';
import { cobrancaAPI } from '../services/api';
import { mensagemDeErro } from '../services/erroApi';
import { Mail, X } from 'lucide-react';

// Cobrança por e-mail ao cliente do documento que falta. Mostra antes de
// enviar, empresa por empresa, quem recebe e o que vai na lista: é e-mail para
// cliente real, e a conferência é a única trava entre o clique e a caixa dele.
const COMP = /^\d{2}\/\d{4}$/;
const dataBR = (d) => (d ? d.split('-').reverse().slice(0, 2).join('/') : '');

export default function CobrarClientes({ aberto, onFechar, competencia = '' }) {
  const [linhas, setLinhas] = useState(null);
  const [marcadas, setMarcadas] = useState(new Set());
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState(null);
  const [resultado, setResultado] = useState(null);
  const [busca, setBusca] = useState('');
  const compValida = COMP.test((competencia || '').trim());

  useEffect(() => {
    if (!aberto) return;
    setLinhas(null); setErro(null); setResultado(null); setBusca('');
    // Nada marcado ao abrir: é e-mail para cliente real, e quem cobra duas
    // empresas não deve ter de desmarcar quarenta.
    setMarcadas(new Set());
    cobrancaAPI.previa(compValida ? competencia : undefined)
      .then(({ data }) => setLinhas(data))
      .catch((e) => setErro(mensagemDeErro(e, 'Não foi possível carregar as pendências')));
  }, [aberto, competencia]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (!aberto) return null;

  const termo = busca.trim().toLowerCase();
  const visiveis = (linhas || []).filter((l) => !termo || l.empresa.toLowerCase().includes(termo));
  const marcaveis = visiveis.filter((l) => l.emails.length).map((l) => l.empresa_id);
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
      const { data } = await cobrancaAPI.enviar([...marcadas], compValida ? competencia.trim() : null);
      setResultado(data);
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
          {linhas && linhas.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 mb-3">
              <input value={busca} onChange={(e) => setBusca(e.target.value)} className="input-field flex-1 min-w-[180px]"
                placeholder="Buscar empresa pelo nome" aria-label="Buscar empresa" />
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
                        {l.cobrada_hoje && <span className="block text-xs text-amber-700">já cobrada hoje</span>}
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
          <button onClick={enviar} disabled={enviando || marcadas.size === 0 || !!resultado}
            className="btn-primary flex items-center gap-2 disabled:opacity-50">
            <Mail size={16} />
            {enviando ? 'Enviando…' : `Enviar para ${marcadas.size} empresa(s)`}
          </button>
        </div>
      </div>
    </div>
  );
}
