import { useState, useEffect } from 'react';
import { useParams } from 'react-router-dom';
import { publicoAPI } from '../services/api';
import { mensagemDeErro } from '../services/erroApi';
import { Upload, CheckCircle2, FileCheck2, AlertTriangle, FileText, X, Loader2 } from 'lucide-react';
import { formatarRazaoSocial } from './razaoSocial';

// Página que o cliente abre pelo link de envio. Desde 2026-11-27 aceita VÁRIOS
// arquivos: cada um entra na hora, o cliente pode tirar o que mandou errado, e
// a tarefa só conclui no "Terminei de enviar". Antes o primeiro arquivo
// concluía e fechava a página.
export default function EnviarComprovante() {
  const { token } = useParams();
  const [ctx, setCtx] = useState(null);
  const [arquivos, setArquivos] = useState([]);
  const [erro, setErro] = useState('');
  const [enviando, setEnviando] = useState('');      // nome do arquivo subindo agora
  const [terminando, setTerminando] = useState(false);
  const [enviado, setEnviado] = useState(false);
  const [dragOver, setDragOver] = useState(false);

  useEffect(() => {
    publicoAPI.contexto(token)
      .then((r) => { setCtx(r.data); setArquivos(r.data.arquivos || []); setEnviado(r.data.ja_enviado); })
      .catch((e) => setErro(mensagemDeErro(e, 'Link inválido ou expirado.')));
  }, [token]);

  // Um por vez, na ordem escolhida: o primeiro vira o comprovante principal.
  const enviar = async (lista) => {
    const files = Array.from(lista || []);
    if (!files.length) return;
    setErro('');
    for (const file of files) {
      setEnviando(file.name);
      try {
        const { data } = await publicoAPI.enviar(token, file);
        setArquivos(data.arquivos || []);
      } catch (e) {
        setErro(`${file.name}: ${mensagemDeErro(e, 'não consegui enviar.')}`);
        break;
      }
    }
    setEnviando('');
  };

  const tirar = async (a) => {
    setErro('');
    try {
      const { data } = await publicoAPI.tirar(token, a.id);
      setArquivos(data.arquivos || []);
    } catch (e) {
      setErro(mensagemDeErro(e, 'Não consegui tirar o arquivo.'));
    }
  };

  const terminar = async () => {
    setTerminando(true); setErro('');
    try {
      await publicoAPI.concluir(token);
      setEnviado(true);
    } catch (e) {
      setErro(mensagemDeErro(e, 'Não consegui encerrar o envio.'));
    } finally { setTerminando(false); }
  };

  const onDrop = (e) => { e.preventDefault(); setDragOver(false); enviar(e.dataTransfer.files); };
  const cheio = ctx && arquivos.length >= (ctx.max_arquivos || 20);

  return (
    // O fundo creme vem do body (index.css): nenhuma cor escrita aqui.
    <div className="min-h-screen flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-white rounded-2xl border border-gray-200 p-6 shadow-sm">
        <div className="flex items-center gap-2 mb-4">
          <FileCheck2 className="text-primary-700" />
          <h1 className="text-lg font-bold text-gray-800">Envio de documentos · Tareffas</h1>
        </div>

        {erro && !ctx && (
          <div className="flex items-center gap-2 text-sm bg-red-50 text-red-600 rounded-lg px-3 py-2">
            <AlertTriangle size={15} /> {erro}
          </div>
        )}

        {ctx && (
          <>
            <div className="text-sm text-gray-600 mb-4 space-y-0.5">
              <p><span className="text-gray-400">Empresa:</span> <strong>{formatarRazaoSocial(ctx.empresa) || '-'}</strong></p>
              <p><span className="text-gray-400">Obrigação:</span> {ctx.obrigacao || ctx.titulo}</p>
              {ctx.competencia && <p><span className="text-gray-400">Competência:</span> {ctx.competencia}</p>}
            </div>

            {enviado ? (
              <div className="flex items-start gap-2 bg-green-50 text-green-700 rounded-lg px-3 py-3 text-sm">
                <CheckCircle2 size={18} className="shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium">
                    {arquivos.length > 1 ? `${arquivos.length} arquivos recebidos.` : 'Arquivo recebido.'} Obrigado!
                  </p>
                  <p className="text-green-600 text-xs mt-0.5">O envio foi encerrado. Você pode fechar esta página.</p>
                </div>
              </div>
            ) : (
              <>
                {!cheio && (
                  <label
                    onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
                    onDragLeave={() => setDragOver(false)}
                    onDrop={onDrop}
                    className={`block cursor-pointer border-2 border-dashed rounded-lg p-6 text-center transition-colors ${
                      dragOver ? 'border-primary-500 bg-primary-50' : 'border-gray-300 hover:border-primary-400'}`}
                  >
                    {enviando ? (
                      <Loader2 size={28} className="mx-auto text-gray-400 mb-2 animate-spin" />
                    ) : (
                      <Upload size={28} className="mx-auto text-gray-400 mb-2" />
                    )}
                    <span className="text-sm text-gray-600 block">
                      {enviando ? `Enviando ${enviando}…`
                        : 'Arraste os arquivos aqui ou clique para selecionar'}
                    </span>
                    <span className="text-xs text-gray-400">
                      Pode mandar mais de um · PDF, Excel ou imagem · até 15 MB cada
                    </span>
                    <input type="file" multiple accept=".pdf,.xlsx,.xls,.png,.jpg,.jpeg" className="hidden"
                      disabled={!!enviando} onChange={(e) => { enviar(e.target.files); e.target.value = ''; }} />
                  </label>
                )}

                {arquivos.length > 0 && (
                  <div className="mt-4">
                    <p className="text-xs text-gray-500 mb-1.5">
                      {arquivos.length === 1 ? '1 arquivo enviado' : `${arquivos.length} arquivos enviados`}
                      {cheio && ` (limite de ${ctx.max_arquivos})`}
                    </p>
                    <ul className="divide-y divide-gray-100 border border-gray-200 rounded-lg">
                      {arquivos.map((a) => (
                        <li key={a.id} className="flex items-center gap-2 px-3 py-2 text-sm text-gray-700">
                          <FileText size={15} className="shrink-0 text-gray-400" />
                          <span className="truncate flex-1" title={a.nome}>{a.nome}</span>
                          <button onClick={() => tirar(a)} disabled={!!enviando || terminando}
                            title="Tirar este arquivo" aria-label={`Tirar ${a.nome}`}
                            className="p-1 rounded text-gray-400 hover:text-red-600 hover:bg-red-50">
                            <X size={15} />
                          </button>
                        </li>
                      ))}
                    </ul>
                    <button onClick={terminar} disabled={!!enviando || terminando}
                      className="btn-primary w-full mt-4 flex items-center justify-center gap-2">
                      {terminando && <Loader2 size={15} className="animate-spin" />}
                      Terminei de enviar
                    </button>
                    <p className="text-xs text-gray-400 mt-2 text-center">
                      Clique depois de mandar todos os arquivos. Até lá, dá para incluir ou tirar.
                    </p>
                  </div>
                )}
                {erro && <p className="text-sm text-red-600 mt-3 flex items-center gap-1"><AlertTriangle size={14} />{erro}</p>}
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
