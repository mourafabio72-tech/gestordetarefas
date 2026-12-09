import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { configuracaoAPI, alertasAPI } from '../services/api';
import { mensagemDeErro } from '../services/erroApi';
import { Bell, Mail, MessageCircle, Clock, Save, Send, Sparkles, PlayCircle } from 'lucide-react';

export default function Notificacoes() {
  const [cfg, setCfg] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testEmail, setTestEmail] = useState('');
  const [msg, setMsg] = useState(null);
  const [slotEnsaio, setSlotEnsaio] = useState('vence_hoje');
  const [ensaio, setEnsaio] = useState(null);
  const [ensaiando, setEnsaiando] = useState(false);
  const [msgAberta, setMsgAberta] = useState(null);
  const [zap, setZap] = useState(null);
  const [conferindoZap, setConferindoZap] = useState(false);

  useEffect(() => { load(); }, []);

  const load = async () => {
    try {
      const { data } = await configuracaoAPI.getNotificacoes();
      setCfg(data);
    } catch (e) {
      console.error('Erro ao carregar config:', e);
    } finally { setLoading(false); }
  };

  const set = (k, v) => setCfg((c) => ({ ...c, [k]: v }));
  const bool = (v) => String(v) === '1' || v === true;

  // Cruza os colaboradores daqui com os usuários cadastrados no ZapContábil.
  const conferirZap = async () => {
    setConferindoZap(true); setMsg(null);
    try {
      const { data } = await configuracaoAPI.zapUsuarios();
      setZap(data);
    } catch (e) {
      setMsg({ ok: false, txt: mensagemDeErro(e, 'Erro ao consultar o ZapContábil') });
    } finally { setConferindoZap(false); }
  };

  // Ensaio: roda a verificação de agora e mostra o que sairia, sem enviar.
  const rodarEnsaio = async () => {
    setEnsaiando(true); setMsg(null); setMsgAberta(null);
    try {
      const { data } = await alertasAPI.verificar({ faixa: slotEnsaio, ensaio: true });
      setEnsaio(data);
    } catch (e) {
      setMsg({ ok: false, txt: mensagemDeErro(e, 'Erro ao rodar o ensaio') });
    } finally { setEnsaiando(false); }
  };

  const salvar = async () => {
    setSaving(true); setMsg(null);
    try {
      // Só envia segredos se o usuário digitou algo (senão mantém o guardado).
      const payload = { ...cfg };
      if (!payload.smtp_pass) delete payload.smtp_pass;
      if (!payload.zap_api_key) delete payload.zap_api_key;
      if (!payload.openai_api_key) delete payload.openai_api_key;
      const { data } = await configuracaoAPI.putNotificacoes(payload);
      setCfg(data);
      setMsg({ ok: true, txt: 'Configuração salva. Os horários já valem para os próximos disparos.' });
    } catch (e) {
      setMsg({ ok: false, txt: mensagemDeErro(e, 'Erro ao salvar') });
    } finally { setSaving(false); }
  };

  const enviarTeste = async () => {
    // Lê do campo também (o autofill do navegador não dispara o onChange do React).
    const email = (testEmail || document.getElementById('teste-email')?.value || '').trim();
    if (!email) {
      setMsg({ ok: false, txt: 'Informe um e-mail no campo "Testar envio para".' });
      return;
    }
    setMsg(null);
    try {
      // Salva o que está na tela ANTES de testar (o teste usa a config salva).
      const payload = { ...cfg };
      if (!payload.smtp_pass) delete payload.smtp_pass;
      if (!payload.zap_api_key) delete payload.zap_api_key;
      if (!payload.openai_api_key) delete payload.openai_api_key;
      const { data: salvo } = await configuracaoAPI.putNotificacoes(payload);
      setCfg(salvo);
      const { data } = await configuracaoAPI.testarEmail(email);
      setMsg(data.success
        ? { ok: true, txt: `E-mail de teste enviado para ${email}. Confira a caixa de entrada (e o spam).` }
        : { ok: false, txt: `Não enviou: ${data.error || 'verifique o SMTP'}` });
    } catch (e) {
      setMsg({ ok: false, txt: mensagemDeErro(e, 'Erro ao testar') });
    }
  };

  const enviarTesteIA = async () => {
    setMsg(null);
    try {
      const payload = { ...cfg };
      if (!payload.smtp_pass) delete payload.smtp_pass;
      if (!payload.zap_api_key) delete payload.zap_api_key;
      if (!payload.openai_api_key) delete payload.openai_api_key;
      const { data: salvo } = await configuracaoAPI.putNotificacoes(payload);
      setCfg(salvo);
      const { data } = await configuracaoAPI.testarIA();
      setMsg(data.ok
        ? { ok: true, txt: `IA respondeu (${data.modelo}): "${data.resposta}". Chave OK ✅` }
        : { ok: false, txt: `IA não respondeu: ${data.erro || 'verifique a chave/modelo'}` });
    } catch (e) {
      setMsg({ ok: false, txt: mensagemDeErro(e, 'Erro ao testar IA') });
    }
  };

  const enviarTesteWhats = async () => {
    const numero = (document.getElementById('teste-whats')?.value || '').trim();
    if (!numero) {
      setMsg({ ok: false, txt: 'Informe um número (ex.: 5521999998888) no teste de WhatsApp.' });
      return;
    }
    setMsg(null);
    try {
      const payload = { ...cfg };
      if (!payload.smtp_pass) delete payload.smtp_pass;
      if (!payload.zap_api_key) delete payload.zap_api_key;
      if (!payload.openai_api_key) delete payload.openai_api_key;
      await configuracaoAPI.putNotificacoes(payload);
      const { data } = await configuracaoAPI.testarWhatsapp(numero);
      setMsg(data.success
        ? { ok: true, txt: `WhatsApp de teste enviado para ${numero}.` }
        : { ok: false, txt: `Não enviou: ${data.error || 'verifique o WhatsApp/ZAP'}` });
    } catch (e) {
      setMsg({ ok: false, txt: mensagemDeErro(e, 'Erro ao testar WhatsApp') });
    }
  };

  if (loading || !cfg) return <div className="flex items-center justify-center h-64">Carregando...</div>;

  const Toggle = ({ chave, label }) => (
    <label className="flex items-center gap-2 cursor-pointer">
      <input type="checkbox" checked={bool(cfg[chave])} onChange={(e) => set(chave, e.target.checked ? '1' : '0')} className="h-4 w-4" />
      <span className="text-sm text-gray-700">{label}</span>
    </label>
  );
  const Campo = ({ chave, label, tipo = 'text', ph = '', hint = '' }) => (
    <div>
      <label className="block text-sm font-medium text-gray-700 mb-1">{label}</label>
      <input type={tipo} value={cfg[chave] ?? ''} onChange={(e) => set(chave, e.target.value)} className="input-field" placeholder={ph} />
      {hint && <p className="text-xs text-gray-400 mt-1">{hint}</p>}
    </div>
  );

  return (
    <div className="max-w-3xl">
      <div className="flex items-center gap-2 mb-6">
        <Bell className="text-primary-700" />
        <div>
          <h1 className="text-2xl font-bold text-gray-800">Notificações</h1>
          <p className="text-sm text-gray-500">Configure os canais, os horários e as regras dos alertas de tarefas.</p>
        </div>
      </div>

      {msg && (
        <div className={`mb-4 px-4 py-3 rounded-lg text-sm ${msg.ok ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'}`}>
          {msg.txt}
        </div>
      )}

      <div className="space-y-6">
        {/* Regras / agendamento */}
        <div className="card">
          <div className="flex items-center gap-2 mb-1"><Clock size={18} className="text-primary-700" /><h2 className="font-semibold">Agendamento e regras</h2></div>
          <p className="text-xs text-gray-500 mb-4">
            Cada faixa de urgência tem os horários dela, e rende uma mensagem própria. A tarefa anda
            sozinha entre as faixas conforme o dia passa. <strong>Escalone os horários</strong>: iguais,
            a pessoa recebe três mensagens de uma vez, que é pior do que uma só.
          </p>
          <div className="grid grid-cols-2 gap-4">
            <Campo chave="horarios_a_vencer" label="📋 A vencer" ph="09:00" hint="Planejamento: no dia da antecedência e na véspera." />
            <Campo chave="horarios_vence_hoje" label="⚠️ Vence hoje" ph="09:30,15:00" hint="Precisa de ação hoje, vale insistir." />
            <Campo chave="horarios_atrasada" label="🚨 Atrasada" ph="17:45" hint="Cobrança. Uma vez por dia basta." />
            <Campo chave="alert_dias_antes" label="Antecedência (dias antes)" tipo="number" hint="Dois toques: neste dia e na véspera. Com 3, avisa faltando 3 e faltando 1, e cala no 2. Conta do PRAZO INTERNO, não do vencimento legal." />
            <Campo chave="alert_gestor_niveis" label="Níveis de gestor na cópia" tipo="number" hint="0 = ninguém acima do responsável. 2 = gestor direto + gestor do gestor." />
          </div>
          <div className="border-t border-gray-100 mt-4 pt-3">
            <p className="text-xs text-gray-500 mb-2">
              O alerta é acompanhamento de tarefa: por padrão vai só para o <strong>responsável</strong>{' '}
              e o <strong>supervisor</strong>, que é o par que a tarefa já tem gravado.
            </p>
            <Toggle chave="alert_cliente" label="Avisar também a EMPRESA (e-mail e/ou WhatsApp do cadastro dela)" />
            <p className="text-xs text-gray-400 mt-1">
              Isto é a pessoa jurídica, não o usuário do tipo cliente. O usuário-cliente que for
              responsável por uma tarefa recebe sempre, pelos dois canais, independente deste
              interruptor. Ligado, o alerta sai também para os contatos da empresa. Confira no
              ensaio antes, é mensagem para cliente real.
            </p>
          </div>
        </div>

        {/* Cobrança ao cliente */}
        <div className="card">
          <div className="flex items-center gap-2 mb-1"><Mail size={18} className="text-primary-700" /><h2 className="font-semibold">Cobrança ao cliente por e-mail</h2></div>
          <p className="text-xs text-gray-500 mb-4">
            Cobra do cliente o documento que ele ainda não mandou (o card "a receber clientes" do Painel).
            Um e-mail por empresa, com a lista e o link de envio de cada documento, para os e-mails do
            cadastro da empresa e dos usuários-cliente. No máximo um por empresa por dia, contando a
            cobrança feita pelo botão. O botão no Painel funciona com a régua ligada ou desligada.
          </p>
          <Toggle chave="cobranca_cliente_ativo" label="Régua automática ligada (e-mail para cliente real)" />
          <div className="grid grid-cols-3 gap-4 mt-4">
            <Campo chave="cobranca_cliente_horario" label="Horário" ph="08:30" hint="Uma vez por dia." />
            <Campo chave="cobranca_dias_antes" label="Dias antes do prazo" tipo="number" hint="Cobra neste dia e no dia do prazo. 0 = só no dia." />
            <Campo chave="cobranca_intervalo_atraso" label="Atrasada: a cada N dias" tipo="number" hint="0 = não insiste depois do prazo." />
          </div>
          <div className="grid grid-cols-3 gap-4 mt-4 items-start">
            <Campo chave="cobranca_dia_mes" label="Disparo mensal: dia" tipo="number"
              hint="Neste dia, cobra toda empresa com pendência, sem olhar prazo. 0 = não. No dia 1, roda depois da geração das tarefas (6h)." />
            <div className="col-span-2 pt-7">
              <Toggle chave="cobranca_regua_prazo" label="Também cobrar pelo prazo (dias antes, no dia e atrasada)" />
            </div>
          </div>
          <p className="text-xs text-gray-400 mt-2">
            O prazo é o prazo interno da tarefa, e, sem ele, o vencimento.
          </p>
        </div>

        {/* E-mail */}
        <div className="card">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2"><Mail size={18} className="text-primary-700" /><h2 className="font-semibold">E-mail (SMTP)</h2></div>
            <Toggle chave="email_ativo" label="Envio de e-mail ativo" />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <Campo chave="smtp_host" label="Servidor (host)" ph="smtp.gmail.com" />
            <Campo chave="smtp_port" label="Porta" ph="587" />
            <Campo chave="smtp_user" label="Usuário" ph="conta@dominio.com" />
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">Senha</label>
              <input type="password" value={cfg.smtp_pass ?? ''} onChange={(e) => set('smtp_pass', e.target.value)} className="input-field"
                placeholder={cfg.smtp_pass_set ? '•••••• (guardada, deixe vazio p/ manter)' : 'senha do SMTP'} />
            </div>
            <Campo chave="smtp_from" label="Remetente (From)" ph="Gestor <no-reply@dominio.com>" />
            <div className="flex items-end pb-2"><Toggle chave="smtp_tls" label="Usar TLS (recomendado)" /></div>
          </div>
          <div className="border-t border-gray-100 mt-4 pt-4 flex items-end gap-3">
            <div className="flex-1">
              <label className="block text-sm font-medium text-gray-700 mb-1">Testar envio para</label>
              <input id="teste-email" type="email" value={testEmail} onChange={(e) => setTestEmail(e.target.value)} className="input-field" placeholder="seu@email.com" />
            </div>
            <button onClick={enviarTeste} className="btn-secondary flex items-center gap-2 h-fit">
              <Send size={16} /> Enviar teste
            </button>
          </div>
          <p className="text-xs text-gray-400 mt-2">Salve as configurações antes de testar.</p>
        </div>

        {/* WhatsApp */}
        <div className="card">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2"><MessageCircle size={18} className="text-primary-700" /><h2 className="font-semibold">WhatsApp (ZapContábil)</h2></div>
            <Toggle chave="whatsapp_ativo" label="Envio de WhatsApp ativo" />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <Campo chave="zap_url" label="URL da API" ph="https://api-bps4.zapcontabil.chat" />
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">API Key</label>
              <input type="password" value={cfg.zap_api_key ?? ''} onChange={(e) => set('zap_api_key', e.target.value)} className="input-field"
                placeholder={cfg.zap_api_key_set ? '•••••• (guardada, deixe vazio p/ manter)' : 'token da API'} />
            </div>
            <Campo chave="zap_phone" label="Número de envio" ph="5521999998888" />
            <Campo chave="zap_connection_from" label="Conexão (connectionFrom)" ph="0" />
          </div>
          <div className="border-t border-gray-100 mt-4 pt-4 flex items-end gap-3">
            <div className="flex-1">
              <label className="block text-sm font-medium text-gray-700 mb-1">Testar envio para (número)</label>
              <input id="teste-whats" type="text" className="input-field" placeholder="5521999998888" />
            </div>
            <button onClick={enviarTesteWhats} className="btn-secondary flex items-center gap-2 h-fit">
              <Send size={16} /> Enviar teste
            </button>
          </div>
          <p className="text-xs text-gray-400 mt-2">Envia uma mensagem de teste ao número informado (formato 55 + DDD + número).</p>
        </div>

        {/* IA (e-validador) */}
        <div className="card">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2"><Sparkles size={18} className="text-primary-700" /><h2 className="font-semibold">IA: reforço do e-validador (OpenAI)</h2></div>
            <Toggle chave="ia_ativo" label="Usar IA no e-validador" />
          </div>
          <p className="text-xs text-gray-500 mb-3">
            Quando o método por palavra-chave não resolve, a IA lê o texto do documento e identifica CNPJ, competência e a obrigação. Só texto (não escaneado) e só nos casos difíceis.
          </p>
          <p className="text-sm text-gray-700">
            Chave da OpenAI: {cfg.openai_api_key_set ? 'guardada' : 'não cadastrada'}. Ela e o modelo ficam em{' '}
            <Link to="/inteligencia-artificial" className="underline text-primary-700">Configuração &gt; Inteligência artificial</Link>.
          </p>
          <div className="border-t border-gray-100 mt-4 pt-4 flex items-center gap-3">
            <button onClick={enviarTesteIA} className="btn-secondary flex items-center gap-2">
              <Sparkles size={16} /> Testar IA
            </button>
            <span className="text-xs text-gray-400">Salva a chave e faz um ping na OpenAI (sem precisar de documento).</span>
          </div>
        </div>

        {/* Conferência do cadastro. O alerta do time sai pelo número que o Zap
            tem para aquele e-mail; e-mail escrito diferente nos dois cadastros
            joga a pessoa em silêncio para o canal de reserva -- ela recebe por
            e-mail e ninguém percebe que o WhatsApp nunca chegou. */}
        <div className="card">
          <div className="flex items-center gap-2 mb-1">
            <MessageCircle size={18} className="text-green-600" />
            <h2 className="text-xl font-semibold">Colaboradores no ZapContábil</h2>
          </div>
          <p className="text-xs text-gray-500 mb-3">
            O aviso do time vai para a linha única do escritório levando o <strong>login</strong> do
            colaborador, e é o que faz o atendimento nascer na conta dele em vez de cair num balaio comum.
            O login é o <strong>atendente</strong> no Zap, achado pelo e-mail. O <strong>contato</strong>{' '}
            só entra como reserva, para quem não tem login lá. Quem não casar em nenhum dos dois recebe
            por e-mail sem avisar ninguém, e é por isso que esta conferência existe.
          </p>
          <button onClick={conferirZap} disabled={conferindoZap} className="btn-secondary flex items-center gap-2">
            <MessageCircle size={16} /> {conferindoZap ? 'Consultando…' : 'Conferir cadastro'}
          </button>

          {zap && (
            <div className="mt-3 border-t border-gray-100 pt-3 text-sm">
              <p className="mb-2">
                <strong>{zap.atendentes}</strong> atendente(s) no Zap •{' '}
                <strong>{zap.contatos_com_numero}</strong> contato(s) com número • linha do escritório:{' '}
                <span className="font-mono">{zap.linha || 'não configurada'}</span>
              </p>
              {zap.atendentes === 0 && (
                <p className="text-xs text-red-700 mb-1">
                  A API não devolveu atendente nenhum. Confira a chave e se o canal está ativo:
                  sem isso ninguém do time recebe pelo painel.
                </p>
              )}
              {!zap.linha && (
                <p className="text-xs text-red-700 mb-1">
                  O “número de origem” está vazio no bloco do WhatsApp. É a linha para onde o aviso do
                  time vai. Sem ela, cada um cai no telefone do próprio cadastro.
                </p>
              )}
              {zap.com_login?.length > 0 && (
                <p className="text-xs text-green-800 mb-1">
                  ✓ {zap.com_login.length} com login no Zap, o aviso cai na conta de cada um:{' '}
                  {zap.com_login.map((c) => c.nome).join(', ')}
                </p>
              )}
              {zap.so_contato?.length > 0 && (
                <p className="text-xs text-amber-700 mb-1">
                  ⚠ Sem login, só contato, recebem no número próprio e sem atendimento direcionado:{' '}
                  {zap.so_contato.map((c) => c.nome).join(', ')}
                </p>
              )}
              {zap.fora_do_zap?.length > 0 && (
                <p className="text-xs text-gray-600 mb-1">
                  Não achei no Zap (confira a grafia do e-mail):{' '}
                  {zap.fora_do_zap.map((c) => `${c.nome}${c.telefone_no_tareffas ? ' (usa o telefone daqui)' : ' (vai por e-mail)'}`).join(', ')}
                </p>
              )}
              <details className="mt-2">
                <summary className="text-xs text-gray-400 cursor-pointer">campos que a API devolveu</summary>
                <p className="text-[11px] text-gray-500 font-mono mt-1">
                  contato: {zap.campos_contato?.join(', ') || '-'}<br />
                  usuário: {zap.campos_usuario?.join(', ') || '-'}
                </p>
              </details>
            </div>
          )}
        </div>

        {/* Ensaio. Existe porque o alerta de verdade sai para o WhatsApp e o
            e-mail do CLIENTE: conferir a régua em produção, sem isto, seria
            mandar mensagem para cliente real. Roda a mesma lógica do horário
            agendado e mostra o que sairia. */}
        <div className="card">
          <div className="flex items-center gap-2 mb-1">
            <PlayCircle size={18} className="text-primary-700" />
            <h2 className="text-xl font-semibold">Ensaio do alerta</h2>
          </div>
          <p className="text-xs text-gray-500 mb-2">
            Roda agora a mesma verificação do horário agendado e mostra quem receberia o quê,
            <strong> sem enviar nada</strong>. É assim que se confere a régua sem disparar mensagem para cliente real.
          </p>
          <p className="text-xs text-gray-500 mb-3">
            <MessageCircle size={12} className="inline text-green-600" /> Gente do escritório
            (<strong>responsável</strong> e <strong>supervisor</strong>) recebe na <strong>linha única</strong>{' '}
            do escritório: o aviso vai com o <em>login</em> dela no ZapContábil (achado pelo e-mail) e o
            atendimento nasce na conta dela. Quem não tem login lá cai no telefone do cadastro e, faltando
            ele, no e-mail.{' '}
            <Mail size={12} className="inline text-blue-600" /> Usuário do tipo <strong>cliente</strong>{' '}
            recebe pelos <strong>dois</strong> canais: ele não abre o painel e não tem supervisor de
            rede. A cadeia de gestores e a empresa ficam de fora, salvo se você ligar em
            “Agendamento e regras”.
          </p>
          <div className="flex flex-wrap items-center gap-3 mb-1">
            <select value={slotEnsaio} onChange={(e) => setSlotEnsaio(e.target.value)}
              className="input-field w-auto">
              <option value="a_vencer">📋 A vencer</option>
              <option value="vence_hoje">⚠️ Vence hoje</option>
              <option value="atrasada">🚨 Atrasada</option>
            </select>
            <button onClick={rodarEnsaio} disabled={ensaiando} className="btn-secondary flex items-center gap-2">
              <PlayCircle size={16} /> {ensaiando ? 'Rodando…' : 'Ver o que sairia agora'}
            </button>
          </div>

          {ensaio && (
            <div className="mt-3 border-t border-gray-100 pt-3">
              <p className="text-sm mb-1">
                <strong>{ensaio.tarefas}</strong> tarefa(s) na régua →{' '}
                <strong>{ensaio.destinatarios}</strong> mensagem(ns).
              </p>
              {ensaio.mensagens?.length > 0 && (
                <div className="mb-3 text-xs text-gray-600">
                  {/* Cada pessoa recebe UMA mensagem com a lista dela. Ver isso
                      antes das tarefas responde a pergunta que se faz primeiro:
                      quanta mensagem vai sair daqui. */}
                  {ensaio.mensagens.map((m, i) => (
                    <span key={i} className="inline-flex items-center gap-1 mr-3">
                      {m.canal === 'whatsapp'
                        ? <MessageCircle size={11} className="text-green-600" />
                        : <Mail size={11} className="text-blue-600" />}
                      {m.nome} <span className="text-gray-400">({m.tarefas})</span>
                    </span>
                  ))}
                  <button type="button" onClick={() => setMsgAberta(msgAberta === 'resumo' ? null : 'resumo')}
                    className="text-primary-700 underline ml-1">
                    {msgAberta === 'resumo' ? 'esconder as mensagens' : 'ver as mensagens'}
                  </button>
                  {msgAberta === 'resumo' && ensaio.mensagens.map((m, i) => (
                    <pre key={i} className="mt-1 p-2 rounded-lg bg-gray-50 text-[11px] whitespace-pre-wrap font-sans text-gray-700">{m.mensagem}</pre>
                  ))}
                </div>
              )}
              {ensaio.tarefas === 0 && (
                <p className="text-xs text-gray-500">
                  Nenhuma tarefa se encaixa neste horário. A régua avisa com a antecedência configurada acima,
                  no dia anterior, no dia do prazo e enquanto estiver atrasada. O horário extra só pega
                  o que vence hoje ou já venceu.
                </p>
              )}
              {ensaio.alertas.map((a) => (
                <div key={a.tarefa_id} className="border-t border-gray-100 py-2 first:border-t-0">
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    <strong className="text-[13px] text-gray-800">{a.tarefa_titulo}</strong>
                    <span className="text-xs text-gray-500">{a.empresa}</span>
                    <span className="ml-auto text-xs text-gray-600 tabular-nums">
                      {a.dias_restantes < 0 ? `atrasada há ${-a.dias_restantes} dia(s)`
                        : a.dias_restantes === 0 ? 'vence hoje'
                        : `faltam ${a.dias_restantes} dia(s)`}
                    </span>
                  </div>
                  <ul className="mt-1 space-y-0.5">
                    {a.despachos.map((d, i) => (
                      <li key={i} className="text-xs text-gray-600 flex items-center gap-1.5">
                        {d.canal === 'whatsapp'
                          ? <MessageCircle size={12} className="shrink-0 text-green-600" />
                          : <Mail size={12} className="shrink-0 text-blue-600" />}
                        <span className="font-medium">{d.papel}</span>
                        <span className="truncate">{d.nome}</span>
                        <span className="text-gray-400 truncate">{d.endereco}</span>
                      </li>
                    ))}
                  </ul>

                </div>
              ))}
            </div>
          )}
        </div>

        <div className="flex justify-end">
          <button onClick={salvar} disabled={saving} className="btn-primary flex items-center gap-2">
            <Save size={18} /> {saving ? 'Salvando...' : 'Salvar configuração'}
          </button>
        </div>
      </div>
    </div>
  );
}
