import { useState, useEffect } from 'react';
import { empresasAPI, usuariosAPI, setoresAPI } from '../services/api';
import { mensagemDeErro } from '../services/erroApi';
import { Plus, Edit2, Trash2, Building2, Lock, Unlock, Upload, Download, X, UserCheck } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { formatarRazaoSocial } from './razaoSocial';
import SeletorResponsaveis from '../components/SeletorResponsaveis';
import { POPOVER_FECHADO, reduzirPopover } from './seletorResponsaveis';

const EMPRESA_VAZIA = {
  razao_social: '', cnpj: '', nome_fantasia: '', email: '', telefone: '',
  endereco: '', regime_tributario: 'indefinido', segmento: '', grupo: '',
  ativo: true, responsavel_id: '', supervisor_id: '',
  fechamento_tipo: '', fechamento_dia: '', inicio_competencia: '',
};

// O servidor grava a competência como MM/AAAA; o campo de mês do navegador
// fala AAAA-MM. A conversão mora só aqui, nos dois sentidos.
const competenciaParaCampo = (c) => {
  const m = /^(\d{2})\/(\d{4})$/.exec(c || '');
  return m ? `${m[2]}-${m[1]}` : '';
};

// Marco de fechamento contábil da empresa. As obrigações que fazem parte do
// processo se posicionam em relação a ele: muda aqui, a cadeia inteira desta
// empresa desloca junto.
const FECHAMENTO = [
  { value: '', label: 'Sem marco definido' },
  { value: 'dia_util', label: 'N-ésimo dia útil' },
  { value: 'dia_fixo', label: 'Dia fixo do mês' },
  { value: 'ultimo_dia_util', label: 'Último dia útil' },
  { value: 'primeiro_dia_util', label: 'Primeiro dia útil' },
];

const REGIMES = [
  { value: 'indefinido', label: 'Indefinido' },
  { value: 'lucro_real', label: 'Lucro Real' },
  { value: 'lucro_presumido', label: 'Lucro Presumido' },
  { value: 'mei', label: 'MEI' },
  { value: 'simples_nacional', label: 'Simples Nacional' },
  { value: 'terceiro_setor', label: 'Terceiro Setor' },
  { value: 'imune', label: 'Imune' },
  { value: 'isento', label: 'Isento' },
];

const SEGMENTOS = [
  { value: '', label: '-' },
  { value: 'comercio', label: 'Comércio' },
  { value: 'servico', label: 'Serviço' },
  { value: 'comercio_servico', label: 'Comércio & Serviço' },
  { value: 'industria', label: 'Indústria' },
  { value: 'holding', label: 'Holding' },
  { value: 'imune', label: 'Imune' },
  { value: 'igreja', label: 'Igreja' },
];

const labelDe = (lista, val) => lista.find((o) => o.value === val)?.label || '-';

export default function Empresas() {
  const [empresas, setEmpresas] = useState([]);
  const [usuarios, setUsuarios] = useState([]);
  const [setores, setSetores] = useState([]);
  const [respSetor, setRespSetor] = useState([]);   // [{setor_id, setor_nome, responsavel_ids}]
  // Qual popover de responsáveis está aberto, e o que foi digitado nele.
  // O estado é uma máquina em `seletorResponsaveis.js`, para a prova em Node
  // conferir que ESC e clique fora fecham o popover sem fechar o modal.
  const [popover, setPopover] = useState(POPOVER_FECHADO);
  const noPopover = (evento) => setPopover((e) => reduzirPopover(e, evento));
  const [loading, setLoading] = useState(true);
  const [showModal, setShowModal] = useState(false);
  const { user } = useAuth();
  // Tarefa aberta que nasceu antes de a matriz ter gente fica sem analista.
  // A janela mostra a prévia (ensaio) e só grava no clique.
  const [semDono, setSemDono] = useState(null);   // { carregando, tarefas, gravando, feito, erro }
  const abrirSemDono = async () => {
    setSemDono({ carregando: true, tarefas: [] });
    try {
      const { data } = await empresasAPI.aplicarResponsaveis(true);
      setSemDono({ carregando: false, tarefas: data.tarefas || [] });
    } catch (err) {
      setSemDono({ carregando: false, tarefas: [], erro: mensagemDeErro(err, 'Erro ao buscar as tarefas sem analista.') });
    }
  };
  const gravarSemDono = async () => {
    setSemDono((s) => ({ ...s, gravando: true, erro: null }));
    try {
      const { data } = await empresasAPI.aplicarResponsaveis(false);
      setSemDono((s) => ({ ...s, gravando: false, feito: data.tarefas_atribuidas }));
    } catch (err) {
      setSemDono((s) => ({ ...s, gravando: false, erro: mensagemDeErro(err, 'Erro ao preencher os analistas.') }));
    }
  };
  // O popover morre junto com o modal, e num ponto só. O `setor_id` é o mesmo
  // em todas as empresas, então um popover que sobrevive ao fechamento reabre
  // sozinho na PRÓXIMA empresa, já com a busca da anterior dentro.
  useEffect(() => {
    if (!showModal) noPopover({ tipo: 'fechar' });
  }, [showModal]);
  const [editingEmpresa, setEditingEmpresa] = useState(null);
  const [formData, setFormData] = useState(EMPRESA_VAZIA);
  const [importResult, setImportResult] = useState(null);
  const [importing, setImporting] = useState(false);
  const [filtros, setFiltros] = useState({ razao: '', cnpj: '', regime: '', grupo: '', situacao: 'ativa' });

  const so = (s) => (s || '').toString().toLowerCase();
  const empresasFiltradas = empresas.filter((e) => {
    if (filtros.razao && !so(e.razao_social).includes(so(filtros.razao))) return false;
    if (filtros.cnpj && !(e.cnpj || '').replace(/\D/g, '').includes(filtros.cnpj.replace(/\D/g, ''))) return false;
    if (filtros.regime && e.regime_tributario !== filtros.regime) return false;
    if (filtros.grupo && !so(e.grupo).includes(so(filtros.grupo))) return false;
    if (filtros.situacao === 'ativa' && e.ativo === false) return false;
    if (filtros.situacao === 'inativa' && e.ativo !== false) return false;
    return true;
  });

  const handleImport = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';  // permite reimportar o mesmo arquivo
    if (!file) return;
    setImporting(true); setImportResult(null);
    try {
      const { data } = await empresasAPI.importar(file);
      setImportResult(data);
      loadEmpresas();
    } catch (err) {
      alert(mensagemDeErro(err, 'Erro ao importar a planilha.'));
    } finally {
      setImporting(false);
    }
  };

  const [importandoResp, setImportandoResp] = useState(false);
  const handleImportResp = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setImportandoResp(true);
    try {
      const { data } = await empresasAPI.importarResponsaveis(file);
      if (data.erro) { alert(data.erro); return; }
      const r = data.resumo || {};
      let msg = `${r.empresas} empresa(s): ${r.marcados} setor(es) marcado(s), ${r.desmarcados} desmarcado(s), ${r.erros} erro(s).`;
      if (r.tarefas_canceladas) msg += ` ${r.tarefas_canceladas} tarefa(s) em aberto de setor desmarcado cancelada(s) como "não se aplica".`;
      const avisos = (data.detalhes || []).filter((d) => d.status !== 'ok');
      if (avisos.length) msg += `\n\n` + avisos.slice(0, 30).map((d) => `• ${d.linha}: ${d.detalhe}`).join('\n');
      alert(msg);
      loadEmpresas();
    } catch (err) {
      alert(mensagemDeErro(err, 'Erro ao importar responsáveis.'));
    } finally {
      setImportandoResp(false);
    }
  };

  useEffect(() => {
    loadEmpresas();
  }, []);

  const loadEmpresas = async () => {
    try {
      const [emp, us, st] = await Promise.all([empresasAPI.list(true), usuariosAPI.list(), setoresAPI.list()]);
      setEmpresas(emp.data);
      setUsuarios(us.data);
      setSetores(st.data);
    } catch (error) {
      console.error('Erro ao carregar empresas:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    try {
      const payload = {
        ...formData,
        responsavel_id: formData.responsavel_id ? parseInt(formData.responsavel_id) : null,
        supervisor_id: formData.supervisor_id ? parseInt(formData.supervisor_id) : null,
      };
      let empresaId;
      if (editingEmpresa) {
        const resp = await empresasAPI.update(editingEmpresa.id, payload);
        empresaId = editingEmpresa.id;
        const c = parseInt(resp?.headers?.['x-tarefas-canceladas'] || '0', 10);
        if (c > 0) alert(`${c} tarefa(s) em aberto antes do início das obrigações foram canceladas como "não se aplica".`);
      } else {
        const resp = await empresasAPI.create(payload);
        empresaId = resp.data.id;
        const n = parseInt(resp?.headers?.['x-tarefas-geradas'] || '0', 10);
        if (n > 0) alert(`Empresa cadastrada. ${n} tarefa(s) do mês gerada(s) automaticamente pelas obrigações que se aplicam.`);
      }
      // Grava a matriz: só os setores que a empresa ATENDE
      const itens = respSetor.filter((r) => r.atende).map((r) => ({
        setor_id: r.setor_id,
        responsavel_ids: (r.responsavel_ids || []).map(Number),
      }));
      await empresasAPI.setResponsaveisSetor(empresaId, itens);
      setShowModal(false);
      setEditingEmpresa(null);
      setFormData(EMPRESA_VAZIA);
      loadEmpresas();
    } catch (error) {
      console.error('Erro empresa:', error.response?.data || error.message);
      alert(mensagemDeErro(error, 'Erro ao salvar empresa'));
    }
  };

  const handleEdit = (empresa) => {
    setEditingEmpresa(empresa);
    setFormData({
      razao_social: empresa.razao_social,
      cnpj: empresa.cnpj || '',
      nome_fantasia: empresa.nome_fantasia || '',
      email: empresa.email || '',
      telefone: empresa.telefone || '',
      endereco: empresa.endereco || '',
      regime_tributario: empresa.regime_tributario || 'indefinido',
      fechamento_tipo: empresa.fechamento_tipo || '',
      fechamento_dia: empresa.fechamento_dia ?? '',
      inicio_competencia: competenciaParaCampo(empresa.inicio_competencia),
      segmento: empresa.segmento || '',
      grupo: empresa.grupo || '',
      ativo: empresa.ativo !== false,
      responsavel_id: empresa.responsavel_id || '',
      supervisor_id: empresa.supervisor_id || '',
    });
    setRespSetor(setores.map((s) => ({ setor_id: s.id, setor_nome: s.nome, atende: true, responsavel_ids: [] })));
    empresasAPI.getResponsaveisSetor(empresa.id)
      .then((r) => setRespSetor(r.data.map((x) => ({
        ...x,
        atende: x.atende !== false,
        // O servidor manda a lista; o campo antigo de um só continua chegando e
        // serve de rede para vínculo gravado antes desta tela existir.
        responsavel_ids: x.responsavel_ids && x.responsavel_ids.length
          ? x.responsavel_ids
          : (x.responsavel_id ? [x.responsavel_id] : []),
      }))))
      .catch(() => {});
    setShowModal(true);
  };

  const handleDelete = async (id) => {
    if (confirm('Tem certeza que deseja desativar esta empresa?')) {
      try {
        await empresasAPI.delete(id);
        loadEmpresas();
      } catch (error) {
        alert('Erro ao desativar empresa');
      }
    }
  };

  const handleBloquear = async (empresa) => {
    const nova = !empresa.bloqueado;
    const msg = nova
      ? 'Bloquear esta empresa? As tarefas/demandas dela vão sumir das listas e o gerador vai ignorá-la.'
      : 'Desbloquear esta empresa? As tarefas dela voltam a aparecer.';
    if (!confirm(msg)) return;
    try {
      await empresasAPI.bloquear(empresa.id, nova);
      loadEmpresas();
    } catch (error) {
      alert('Erro ao bloquear empresa');
    }
  };

  const formatCNPJ = (value) => {
    const nums = value.replace(/\D/g, '').slice(0, 14);
    return nums
      .replace(/^(\d{2})(\d)/, '$1.$2')
      .replace(/^(\d{2})\.(\d{3})(\d)/, '$1.$2.$3')
      .replace(/\.(\d{3})(\d)/, '.$1/$2')
      .replace(/(\d{4})(\d)/, '$1-$2');
  };

  if (loading) {
    return <div className="flex items-center justify-center h-64">Carregando...</div>;
  }

  return (
    <div>
      <div className="flex justify-between items-center mb-6">
        <h1 className="text-2xl font-bold text-gray-800">Empresas</h1>
        <div className="flex items-center gap-2">
          <button onClick={() => empresasAPI.baixarModelo()} className="btn-secondary flex items-center gap-2">
            <Download size={16} />
            Baixar modelo
          </button>
          <label className="btn-secondary flex items-center gap-2 cursor-pointer">
            <Upload size={16} />
            {importing ? 'Importando…' : 'Importar Excel'}
            <input type="file" accept=".xlsx,.xls" className="hidden" onChange={handleImport} disabled={importing} />
          </label>
          <button onClick={() => empresasAPI.baixarModeloResponsaveis()} className="btn-secondary flex items-center gap-2"
            title="Modelo p/ importar responsável por setor (CNPJ + colunas de setor)">
            <Download size={16} /> Modelo resp.
          </button>
          <label className={`btn-secondary flex items-center gap-2 cursor-pointer ${importandoResp ? 'opacity-60 pointer-events-none' : ''}`}
            title="Importar responsável por setor: célula preenchida marca; vazia desmarca">
            <Upload size={16} /> {importandoResp ? 'Importando…' : 'Importar resp.'}
            <input type="file" accept=".xlsx,.xls" className="hidden" onChange={handleImportResp} />
          </label>
          {user?.grupo === 'admin' && (
            <button onClick={abrirSemDono} className="btn-secondary flex items-center gap-2"
              title="Tarefas em aberto sem analista que já têm responsável no cadastro da empresa">
              <UserCheck size={16} /> Tarefas sem analista
            </button>
          )}
          <button
            onClick={() => {
              setEditingEmpresa(null);
              setFormData(EMPRESA_VAZIA);
              setRespSetor(setores.map((s) => ({ setor_id: s.id, setor_nome: s.nome, atende: true, responsavel_ids: [] })));
              setShowModal(true);
            }}
            className="btn-primary flex items-center gap-2"
          >
            <Plus size={18} />
            Nova Empresa
          </button>
        </div>
      </div>

      {importResult && (
        <div className="card mb-4">
          <div className="flex items-start justify-between">
            <div className="flex flex-wrap gap-2">
              <span className="px-3 py-1 rounded-full text-sm bg-green-100 text-green-700">Criadas: {importResult.resumo?.criadas ?? 0}</span>
              <span className="px-3 py-1 rounded-full text-sm bg-sky-100 text-sky-700">Atualizadas: {importResult.resumo?.atualizadas ?? 0}</span>
              {importResult.resumo?.erros > 0 && (
                <span className="px-3 py-1 rounded-full text-sm bg-red-100 text-red-700">Erros: {importResult.resumo.erros}</span>
              )}
              <span className="px-3 py-1 rounded-full text-sm bg-gray-100 text-gray-600">Total: {importResult.resumo?.total ?? 0}</span>
            </div>
            <button onClick={() => setImportResult(null)} className="text-gray-400 hover:text-gray-600"><X size={18} /></button>
          </div>
          {importResult.erro && <p className="text-sm text-red-600 mt-2">{importResult.erro}</p>}
          {importResult.detalhes?.some((d) => d.status === 'erro') && (
            <ul className="text-xs text-red-600 mt-3 space-y-0.5">
              {importResult.detalhes.filter((d) => d.status === 'erro').map((d, i) => (
                <li key={i}>{d.linha}: {d.detalhe}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="card mb-4">
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
          <input className="input-field" placeholder="Razão social"
            value={filtros.razao} onChange={(e) => setFiltros({ ...filtros, razao: e.target.value })} />
          <input className="input-field" placeholder="CNPJ"
            value={filtros.cnpj} onChange={(e) => setFiltros({ ...filtros, cnpj: e.target.value })} />
          <select className="input-field" value={filtros.regime} onChange={(e) => setFiltros({ ...filtros, regime: e.target.value })}>
            <option value="">Todos os regimes</option>
            {REGIMES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
          </select>
          <input className="input-field" placeholder="Grupo econômico"
            value={filtros.grupo} onChange={(e) => setFiltros({ ...filtros, grupo: e.target.value })} />
          <select className="input-field" value={filtros.situacao} onChange={(e) => setFiltros({ ...filtros, situacao: e.target.value })}>
            <option value="ativa">Ativas</option>
            <option value="inativa">Inativas</option>
            <option value="todas">Todas</option>
          </select>
        </div>
      </div>

      <div className="card">
        {empresasFiltradas.length === 0 ? (
          <div className="text-center py-12">
            <Building2 size={48} className="mx-auto text-gray-300 mb-4" />
            <p className="text-gray-500">{empresas.length === 0 ? 'Nenhuma empresa cadastrada' : 'Nenhuma empresa com esses filtros'}</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table-app">
              <thead>
                <tr className="border-b border-gray-200">
                  <th className="text-left font-semibold text-gray-600">Código</th>
                  <th className="text-left font-semibold text-gray-600">Razão Social</th>
                  <th className="text-left font-semibold text-gray-600">CNPJ</th>
                  <th className="text-left font-semibold text-gray-600">Regime</th>
                  <th className="text-left font-semibold text-gray-600">Grupo</th>
                  <th className="text-left font-semibold text-gray-600">Situação</th>
                  <th className="text-right font-semibold text-gray-600">Ações</th>
                </tr>
              </thead>
              <tbody>
                {empresasFiltradas.map((empresa) => (
                  <tr key={empresa.id} className="border-b border-gray-100 hover:bg-gray-50">
                    <td className="text-gray-500 font-mono">#{empresa.id}</td>
                    {/* Esta é a tela onde a razão social é editada, e o
                        formulário abre com o valor cru. O title revela como
                        está no cadastro, para ninguém achar que a lista mostra
                        uma coisa e o campo, outra. */}
                    <td title={`Cadastrado como: ${empresa.razao_social}`}>
                      {formatarRazaoSocial(empresa.razao_social)}
                      {empresa.bloqueado && (
                        <span className="ml-2 px-2 py-0.5 text-xs rounded-full bg-red-100 text-red-700">Bloqueada</span>
                      )}
                    </td>
                    <td>{empresa.cnpj || '-'}</td>
                    <td>{labelDe(REGIMES, empresa.regime_tributario)}</td>
                    <td>{empresa.grupo || '-'}</td>
                    <td>
                      <span className={`px-2 py-0.5 text-xs rounded-full ${
                        empresa.ativo === false ? 'bg-gray-200 text-gray-600' : 'bg-green-100 text-green-700'}`}>
                        {empresa.ativo === false ? 'Inativa' : 'Ativa'}
                      </span>
                    </td>
                    <td>
                      <div className="flex justify-end gap-2">
                        <button
                          onClick={() => handleBloquear(empresa)}
                          title={empresa.bloqueado ? 'Desbloquear' : 'Bloquear'}
                          className={`p-2 rounded-lg transition-colors ${empresa.bloqueado ? 'text-green-600 hover:bg-green-50' : 'text-amber-600 hover:bg-amber-50'}`}
                        >
                          {empresa.bloqueado ? <Unlock size={16} /> : <Lock size={16} />}
                        </button>
                        <button
                          onClick={() => handleEdit(empresa)}
                          className="p-2 text-blue-600 hover:bg-blue-50 rounded-lg transition-colors"
                        >
                          <Edit2 size={16} />
                        </button>
                        <button
                          onClick={() => handleDelete(empresa.id)}
                          className="p-2 text-red-600 hover:bg-red-50 rounded-lg transition-colors"
                        >
                          <Trash2 size={16} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {showModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl w-full max-w-2xl max-h-[90vh] overflow-y-auto">
            <div className="p-4 border-b border-gray-200">
              <h2 className="text-xl font-semibold">
                {editingEmpresa ? 'Editar Empresa' : 'Nova Empresa'}
              </h2>
            </div>
            <form onSubmit={handleSubmit} className="p-4 grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="sm:col-span-2">
                <label className="block text-sm font-medium text-gray-700 mb-1">Razão Social *</label>
                <input
                  type="text"
                  value={formData.razao_social}
                  onChange={(e) => setFormData({ ...formData, razao_social: e.target.value })}
                  className="input-field"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">CNPJ</label>
                <input
                  type="text"
                  value={formData.cnpj}
                  onChange={(e) => setFormData({ ...formData, cnpj: formatCNPJ(e.target.value) })}
                  className="input-field"
                  placeholder="00.000.000/0000-00"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Nome Fantasia</label>
                <input
                  type="text"
                  value={formData.nome_fantasia}
                  onChange={(e) => setFormData({ ...formData, nome_fantasia: e.target.value })}
                  className="input-field"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Email</label>
                {/* Texto, e não type="email": a ficha aceita mais de um
                    endereço, e cada um recebe a guia (2026-10-28). */}
                <input
                  type="text"
                  inputMode="email"
                  maxLength={300}
                  placeholder="financeiro@cliente.com.br; socio@cliente.com.br"
                  value={formData.email}
                  onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                  className="input-field"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Telefone</label>
                <input
                  type="text"
                  value={formData.telefone}
                  onChange={(e) => setFormData({ ...formData, telefone: e.target.value })}
                  className="input-field"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Regime tributário</label>
                <select
                  value={formData.regime_tributario}
                  onChange={(e) => setFormData({ ...formData, regime_tributario: e.target.value })}
                  className="input-field"
                >
                  {REGIMES.map((r) => (
                    <option key={r.value} value={r.value}>{r.label}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Segmento</label>
                <select
                  value={formData.segmento}
                  onChange={(e) => setFormData({ ...formData, segmento: e.target.value })}
                  className="input-field"
                >
                  {SEGMENTOS.map((s) => (
                    <option key={s.value} value={s.value}>{s.label}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Grupo de empresas</label>
                <input
                  type="text"
                  value={formData.grupo}
                  onChange={(e) => setFormData({ ...formData, grupo: e.target.value })}
                  className="input-field"
                  placeholder="ex.: Markbuilding"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  Fechamento contábil
                </label>
                <div className="flex gap-2">
                  <select
                    value={formData.fechamento_tipo}
                    onChange={(e) => setFormData({ ...formData, fechamento_tipo: e.target.value })}
                    className="input-field"
                  >
                    {FECHAMENTO.map((f) => (
                      <option key={f.value} value={f.value}>{f.label}</option>
                    ))}
                  </select>
                  {(formData.fechamento_tipo === 'dia_util' || formData.fechamento_tipo === 'dia_fixo') && (
                    <input
                      type="number" min="1" max="31"
                      value={formData.fechamento_dia}
                      onChange={(e) => setFormData({ ...formData, fechamento_dia: e.target.value })}
                      className="input-field w-24"
                      placeholder={formData.fechamento_tipo === 'dia_util' ? '10' : '15'}
                    />
                  )}
                </div>
                <p className="text-xs text-gray-500 mt-1">
                  Quando esta empresa fecha o mês. As obrigações marcadas como etapa do
                  fechamento vencem em relação a esta data: muda aqui e todas se ajustam.
                  Preencha sempre: em branco, as etapas do fechamento caem numa data de
                  reserva da obrigação, que não é a deste cliente.
                </p>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  Início das obrigações
                </label>
                <input
                  type="month"
                  value={formData.inicio_competencia}
                  onChange={(e) => setFormData({ ...formData, inicio_competencia: e.target.value })}
                  className="input-field"
                />
                <p className="text-xs text-gray-500 mt-1">
                  Primeira competência que o escritório assume. Antes dela nada é gerado, e o
                  que já estiver em aberto é cancelado ao salvar. Em branco, sem corte.
                </p>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Situação</label>
                <select
                  value={formData.ativo ? 'ativa' : 'inativa'}
                  onChange={(e) => setFormData({ ...formData, ativo: e.target.value === 'ativa' })}
                  className="input-field"
                >
                  <option value="ativa">Ativa</option>
                  <option value="inativa">Inativa</option>
                </select>
              </div>
              <div className="sm:col-span-2">
                <label className="block text-sm font-medium text-gray-700 mb-1">Responsável por setor</label>
                <div className="border border-gray-200 rounded-lg divide-y divide-gray-100">
                  {respSetor.length === 0 && (
                    <p className="text-xs text-gray-400 px-3 py-2">Cadastre setores para definir os responsáveis.</p>
                  )}
                  {/* Grade, e não listagem: as linhas são setores de UMA empresa, não
                      registros comparáveis entre si. Por isso não leva filtro por
                      coluna, ordenação, exportar nem menu sanduíche. O checkbox
                      "atende" continua checkbox porque só grava no submit do modal:
                      clicar nele não muda nada agora. */}
                  {respSetor.map((r, i) => (
                    <div key={r.setor_id} className="flex items-center gap-2 px-3 py-1.5">
                      <label className="flex items-center gap-1.5 w-36 shrink-0 cursor-pointer" title="A empresa contratou este serviço?">
                        <input type="checkbox" checked={r.atende}
                          onChange={(e) => setRespSetor((arr) => arr.map((x, j) => j === i ? { ...x, atende: e.target.checked } : x))}
                          className="check-app" />
                        <span className="text-sm text-gray-600">{r.setor_nome}</span>
                      </label>
                      <SeletorResponsaveis
                        modo="popover"
                        chave={r.setor_id}
                        usuarios={usuarios}
                        valor={r.responsavel_ids}
                        desabilitado={!r.atende}
                        vazio={r.atende ? 'sem responsável' : 'não atende'}
                        aberto={popover.aberto === r.setor_id}
                        busca={popover.busca}
                        onAbrir={(chave) => noPopover({ tipo: 'abrir', chave })}
                        onFechar={() => noPopover({ tipo: 'fechar' })}
                        onBuscar={(texto) => noPopover({ tipo: 'buscar', texto })}
                        onChange={(ids) => setRespSetor((arr) => arr.map((x, j) => j === i ? { ...x, responsavel_ids: ids } : x))}
                      />
                    </div>
                  ))}
                </div>
                <p className="text-xs text-gray-500 mt-1">Marque só os setores que a empresa contratou. Setor desmarcado não gera tarefa. Pode escolher mais de uma pessoa por setor: a tarefa nasce uma só, com todas elas, e o supervisor sai do gestor da primeira.</p>
              </div>
              <div className="sm:col-span-2">
                <label className="block text-sm font-medium text-gray-700 mb-1">Endereço</label>
                <textarea
                  value={formData.endereco}
                  onChange={(e) => setFormData({ ...formData, endereco: e.target.value })}
                  className="input-field"
                  rows={2}
                />
              </div>
              <div className="flex gap-3 pt-2 sm:col-span-2">
                <button type="button" onClick={() => setShowModal(false)} className="btn-secondary flex-1">
                  Cancelar
                </button>
                <button type="submit" className="btn-primary flex-1">
                  {editingEmpresa ? 'Salvar' : 'Cadastrar'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      {semDono && (
        <div className="fixed inset-0 bg-black/50 backdrop-blur-[2px] flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl w-[96vw] md:w-[89vw] max-h-[90vh] flex flex-col">
            <div className="p-4 border-b border-gray-200 flex items-center justify-between">
              <h2 className="text-xl font-semibold">Tarefas sem analista</h2>
              <button type="button" aria-label="Fechar" onClick={() => setSemDono(null)}
                className="text-gray-400 hover:text-gray-600"><X size={20} /></button>
            </div>
            <div className="p-4 overflow-y-auto space-y-3">
              {semDono.carregando ? (
                <p className="text-sm text-gray-500">Carregando…</p>
              ) : semDono.feito !== undefined ? (
                <div className="px-3 py-2 rounded-lg text-sm bg-green-50 text-green-800">
                  {semDono.feito} tarefa(s) receberam o analista do cadastro da empresa.
                </div>
              ) : semDono.tarefas.length === 0 ? (
                <p className="text-sm text-gray-600">
                  Nenhuma tarefa em aberto sem analista com responsável no cadastro. Se ainda há tarefa
                  com Analista vazio, falta escolher o responsável daquele setor na empresa.
                </p>
              ) : (
                <>
                  <p className="text-sm text-gray-600">
                    {semDono.tarefas.length} tarefa(s) em aberto nasceram antes de a empresa ter responsável
                    no setor. Elas vão receber quem está no cadastro hoje. Tarefa que já tem analista não muda.
                  </p>
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="text-left text-xs uppercase text-gray-500 border-b">
                          <th className="py-2 pr-3">Tarefa</th>
                          <th className="py-2 pr-3">Competência</th>
                          <th className="py-2 pr-3">Empresa</th>
                          <th className="py-2 pr-3">Setor</th>
                          <th className="py-2">Vai para</th>
                        </tr>
                      </thead>
                      <tbody>
                        {semDono.tarefas.map((t) => (
                          <tr key={t.tarefa_id} className="border-b border-gray-100">
                            <td className="py-1.5 pr-3">{t.titulo}</td>
                            <td className="py-1.5 pr-3">{t.competencia}</td>
                            <td className="py-1.5 pr-3">{t.empresa}</td>
                            <td className="py-1.5 pr-3">{t.setor}</td>
                            <td className="py-1.5">{(t.responsaveis || []).join(', ')}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
              {semDono.erro && (
                <div className="px-3 py-2 rounded-lg text-sm bg-red-50 text-red-700">{semDono.erro}</div>
              )}
            </div>
            <div className="p-4 border-t border-gray-200 flex justify-end gap-3">
              {semDono.feito !== undefined || !semDono.tarefas.length ? (
                <button type="button" onClick={() => setSemDono(null)} className="btn-secondary">Fechar</button>
              ) : (
                <>
                  <button type="button" onClick={() => setSemDono(null)} className="btn-secondary">Cancelar</button>
                  <button type="button" onClick={gravarSemDono} disabled={semDono.gravando}
                    className="btn-primary flex items-center gap-2 disabled:opacity-40">
                    <UserCheck size={16} />
                    {semDono.gravando ? 'Gravando…' : `Preencher ${semDono.tarefas.length} tarefa(s)`}
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}