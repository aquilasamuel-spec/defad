from flask import Blueprint, render_template, request, redirect, url_for, flash, session, current_app
from models import db, Inscricao, ParcelaPagamento, Produto, Saida
from datetime import datetime, date
from dateutil.relativedelta import relativedelta
import os
import random
import string

bp = Blueprint('main', __name__)

def crc16(data: str) -> str:
    polynomial = 0x1021
    crc = 0xFFFF
    for byte in data.encode('utf-8'):
        crc ^= (byte << 8)
        for _ in range(8):
            if (crc & 0x8000):
                crc = (crc << 1) ^ polynomial
            else:
                crc = (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"

def generate_pix(amount: float) -> str:
    key = "0a3f0867-d2ab-42f7-b209-4ad24deeeb03"
    name = "FUNDACAO ALBERTINA BRITO"[:25] # max 25 chars
    city = "BRASILIA"[:15] # max 15 chars
    txid = "***"
    
    payloadFormat = "000201"
    merchantAccount = f"0014br.gov.bcb.pix01{len(key):02d}{key}"
    merchantAccountInfo = f"26{len(merchantAccount):02d}{merchantAccount}"
    merchantCategoryCode = "52040000"
    transactionCurrency = "5303986"
    transactionAmount = f"{amount:.2f}"
    transactionAmountField = f"54{len(transactionAmount):02d}{transactionAmount}"
    countryCode = "5802BR"
    merchantName = f"59{len(name):02d}{name}"
    merchantCity = f"60{len(city):02d}{city}"
    additionalDataFieldTemplate = f"05{len(txid):02d}{txid}"
    additionalData = f"62{len(additionalDataFieldTemplate):02d}{additionalDataFieldTemplate}"

    payload = f"{payloadFormat}{merchantAccountInfo}{merchantCategoryCode}{transactionCurrency}{transactionAmountField}{countryCode}{merchantName}{merchantCity}{additionalData}6304"
    crc = crc16(payload)
    return payload + crc

def get_max_parcelas():
    # O evento é em Novembro.
    # Maio: até 6x (Maio, Jun, Jul, Ago, Set, Out)
    hoje = date.today()
    mes_evento = 11
    ano_evento = 2026
    
    if hoje.year > ano_evento or (hoje.year == ano_evento and hoje.month >= mes_evento):
        return 1
        
    meses_diferenca = (ano_evento - hoje.year) * 12 + (mes_evento - hoje.month)
    return max(1, meses_diferenca)

@bp.route('/')
def home():
    max_parcelas = get_max_parcelas()
    meses_disponiveis = list(range(1, max_parcelas + 1))
    produtos = Produto.query.all()
    return render_template('home.html', produtos=produtos, meses_disponiveis=meses_disponiveis)

@bp.route('/inscrever', methods=['POST'])
def inscrever():
    tipo_inscricao = request.form.get('tipo_inscricao')
    nome_completo = request.form.get('nome_completo')
    nome_conjuge = request.form.get('nome_conjuge')
    telefone = request.form.get('telefone')
    data_casamento_str = request.form.get('data_casamento')
    local_congregacao = request.form.get('local_congregacao')
    cpf_responsavel = request.form.get('cpf_responsavel')
    qtd_parcelas = int(request.form.get('parcelas', 1))
    dia_vencimento = int(request.form.get('dia_vencimento', 10))

    try:
        data_casamento = datetime.strptime(data_casamento_str, '%Y-%m-%d').date()
    except:
        data_casamento = date.today()

    produto = Produto.query.filter_by(identificador=tipo_inscricao).first()
    if not produto or produto.vagas_disponiveis <= 0:
        return "Desculpe, as vagas para esta opção estão esgotadas.", 400

    # Validador por telefone
    inscricao_existente = Inscricao.query.filter_by(telefone=telefone).first()
    if inscricao_existente:
        return """
        <html>
        <head>
            <title>Erro na Inscrição</title>
            <script src="https://cdn.tailwindcss.com"></script>
        </head>
        <body class="bg-gray-100 h-screen flex items-center justify-center">
            <div class="bg-white p-8 rounded-xl shadow-md text-center max-w-md w-full">
                <svg class="w-16 h-16 text-red-500 mx-auto mb-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"></path></svg>
                <h2 class="text-2xl font-bold text-gray-800 mb-2">Telefone já cadastrado</h2>
                <p class="text-gray-600 mb-6">Este número de WhatsApp já possui uma inscrição. Por favor, volte e substitua o telefone.</p>
                <button onclick="window.history.back()" class="w-full bg-orange-500 hover:bg-orange-600 text-white font-bold py-3 px-4 rounded-lg transition duration-200">
                    Voltar e Corrigir
                </button>
            </div>
        </body>
        </html>
        """, 400

    produto.vagas_ocupadas += 1

    nova_inscricao = Inscricao(
        tipo_inscricao=produto.nome, # Salva o nome real
        nome_completo=nome_completo,
        nome_conjuge=nome_conjuge,
        telefone=telefone,
        data_casamento=data_casamento,
        local_congregacao=local_congregacao,
        cpf_responsavel=cpf_responsavel if tipo_inscricao == 'jantar_hotel' else None
    )
    
    db.session.add(nova_inscricao)
    db.session.commit()

    valor_total = produto.valor
    valor_parcela = round(valor_total / qtd_parcelas, 2)

    hoje = date.today()
    for i in range(qtd_parcelas):
        mes_vencimento = hoje.month + i
        ano_vencimento = hoje.year
        
        while mes_vencimento > 12:
            mes_vencimento -= 12
            ano_vencimento += 1
        
        try:
            data_venc = date(ano_vencimento, mes_vencimento, dia_vencimento)
        except ValueError:
            # Caso dia inválido (ex: 30 de fev), pega o primeiro dia do próximo mês e volta 1 dia
            prox_mes = mes_vencimento + 1
            ano_prox = ano_vencimento
            if prox_mes > 12:
                prox_mes = 1
                ano_prox += 1
            data_venc = date(ano_prox, prox_mes, 1) - relativedelta(days=1)

        nova_parcela = ParcelaPagamento(
            inscricao_id=nova_inscricao.id,
            numero_parcela=i+1,
            valor_parcela=valor_parcela,
            data_vencimento=data_venc,
            chave_pix_copia_cola=generate_pix(valor_parcela)
        )
        db.session.add(nova_parcela)
    
    db.session.commit()

    try:
        from whatsapp import send_message, send_file_by_upload
        from fpdf import FPDF
        import io
        
        # Gerar o PDF de Comprovante de Solicitação
        pdf = FPDF()
        pdf.add_page()
        
        # Cabeçalho
        pdf.set_font("helvetica", "B", 22)
        pdf.set_text_color(30, 41, 59) # Slate 800
        pdf.cell(0, 12, "Inscrição Solicitada", new_x="LMARGIN", new_y="NEXT", align="C")
        pdf.set_font("helvetica", "", 11)
        pdf.set_text_color(100, 116, 139) # Slate 500
        pdf.cell(0, 8, f"Obrigado, {nome_completo}. Sua vaga foi reservada.", new_x="LMARGIN", new_y="NEXT", align="C")
        pdf.ln(4)
        pdf.set_draw_color(226, 232, 240) # Slate 200
        pdf.line(15, pdf.get_y(), 195, pdf.get_y())
        pdf.ln(6)
        
        # Resumo da Inscrição
        pdf.set_font("helvetica", "B", 14)
        pdf.set_text_color(30, 41, 59)
        pdf.cell(0, 8, "Resumo da Inscrição", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
        
        pdf.set_font("helvetica", "", 10)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(90, 5, "Tipo", new_x="RIGHT")
        pdf.cell(90, 5, "Cônjuge", new_x="LMARGIN", new_y="NEXT")
        
        pdf.set_font("helvetica", "B", 11)
        pdf.set_text_color(51, 65, 85)
        pdf.cell(90, 6, tipo_inscricao.replace('_', ' + ').title(), new_x="RIGHT")
        pdf.cell(90, 6, nome_conjuge, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)
        
        pdf.set_font("helvetica", "", 10)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(90, 5, "Status Geral", new_x="LMARGIN", new_y="NEXT")
        
        pdf.set_font("helvetica", "B", 11)
        pdf.set_text_color(234, 179, 8) # Yellow 500
        pdf.cell(90, 6, "Pendente", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(6)
        
        pdf.set_draw_color(226, 232, 240)
        pdf.line(15, pdf.get_y(), 195, pdf.get_y())
        pdf.ln(6)
        
        # Plano de Pagamento
        pdf.set_font("helvetica", "B", 14)
        pdf.set_text_color(30, 41, 59)
        pdf.cell(0, 8, "Plano de Pagamento", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)
        
        # Tabela cabeçalho
        pdf.set_font("helvetica", "B", 10)
        pdf.set_text_color(71, 85, 105)
        pdf.set_fill_color(248, 250, 252)
        pdf.cell(30, 8, "Parcela", border=0, align="C", fill=True)
        pdf.cell(50, 8, "Vencimento", border=0, align="C", fill=True)
        pdf.cell(50, 8, "Valor", border=0, align="C", fill=True)
        pdf.cell(50, 8, "Status", border=0, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")
        
        # Tabela linhas
        pdf.set_font("helvetica", "", 10)
        pdf.set_text_color(71, 85, 105)
        for i, parc in enumerate(nova_inscricao.parcelas):
            pdf.cell(30, 8, f"{i+1}x", border="B", align="C")
            pdf.cell(50, 8, parc.data_vencimento.strftime("%d/%m/%Y"), border="B", align="C")
            pdf.cell(50, 8, f"R$ {parc.valor_parcela:.2f}", border="B", align="C")
            pdf.cell(50, 8, "Pendente", border="B", align="C", new_x="LMARGIN", new_y="NEXT")
            
        # Adicionar QR Code e Chave PIX ao final do PDF
        try:
            import urllib.request
            import urllib.parse
            import tempfile
            import os
            
            primeira_parcela = nova_inscricao.parcelas[0]
            pix_encoded = urllib.parse.quote(primeira_parcela.chave_pix_copia_cola)
            qr_url = f"https://api.qrserver.com/v1/create-qr-code/?size=300x300&data={pix_encoded}"
            
            with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmp_file:
                qr_image_path = tmp_file.name
            urllib.request.urlretrieve(qr_url, qr_image_path)
            
            pdf.ln(8)
            pdf.set_font("helvetica", "B", 12)
            pdf.set_text_color(30, 41, 59)
            pdf.cell(0, 8, "Pagamento da 1ª Parcela", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(2)
            
            # Centralizar imagem 35x35
            pdf.image(qr_image_path, x=87.5, w=35)
            pdf.ln(38)
            
            pdf.set_font("helvetica", "", 9)
            pdf.set_text_color(100, 116, 139)
            pdf.cell(0, 5, "Ou utilize o código PIX Copia e Cola abaixo:", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(1)
            
            pdf.set_font("helvetica", "", 7)
            pdf.set_text_color(148, 163, 184)
            pdf.multi_cell(0, 4, primeira_parcela.chave_pix_copia_cola, align="C")
            
            os.remove(qr_image_path)
        except Exception as e:
            print("Erro ao embutir QR Code no PDF:", e)
            
        pdf_bytes = pdf.output(dest='S')
        
        # Envia Template (Permitido fora da janela de 24h)
        from whatsapp import upload_media, send_template
        media_id = upload_media(bytes(pdf_bytes), "Comprovante_Solicitacao.pdf", "application/pdf")
        
        if media_id:
            components = [
                {
                    "type": "header",
                    "parameters": [
                        {
                            "type": "document",
                            "document": {
                                "id": media_id,
                                "filename": "Comprovante_Solicitacao.pdf"
                            }
                        }
                    ]
                },
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "parameter_name": "nome_inscrito", "text": str(nome_completo)},
                        {"type": "text", "parameter_name": "nome_evento", "text": "Jantar de Casais DEFAD"},
                        {"type": "text", "parameter_name": "link_whatsapp", "text": "responda esta mensagem"}
                    ]
                }
            ]
            send_template(telefone, "inscricao_solicitada", components=components)
        else:
            print("Falha ao fazer upload do PDF da solicitação.")
        
        primeira_parcela = nova_inscricao.parcelas[0]
        
    except Exception as e:
        print("Erro ao enviar WhatsApp de Solicitação:", e)

    return redirect(url_for('main.checkout', id=nova_inscricao.id))

@bp.route('/checkout/<int:id>')
def checkout(id):
    inscricao = Inscricao.query.get_or_404(id)
    return render_template('checkout.html', inscricao=inscricao)

@bp.route('/admin_login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        senha = request.form.get('senha')
        if senha == 'admin123':
            session['admin_logged_in'] = True
            return redirect(url_for('main.admin'))
        else:
            flash('Senha incorreta!', 'error')
    return render_template('login.html')

@bp.route('/admin_logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('main.home'))

@bp.route('/admin')
def admin():
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
    
    inscricoes = Inscricao.query.order_by(Inscricao.data_inscricao.desc()).all()
    produtos = Produto.query.all()
    
    total_inscritos = len(inscricoes)
    
    parcelas_pagas = ParcelaPagamento.query.filter_by(status_parcela='Pago').all()
    valor_arrecadado = sum(p.valor_parcela for p in parcelas_pagas)
    
    parcelas_pendentes = ParcelaPagamento.query.filter_by(status_parcela='Pendente').all()
    valor_a_receber = sum(p.valor_parcela for p in parcelas_pendentes)
    
    saidas = Saida.query.order_by(Saida.data_registro.desc()).all()
    total_saidas = sum(s.valor for s in saidas)
    
    # Saldo em caixa: o que já foi efetivamente recebido menos as saídas
    saldo_caixa = valor_arrecadado - total_saidas
    
    max_parcelas = get_max_parcelas()
    meses_disponiveis = list(range(1, max_parcelas + 1))
    
    return render_template('admin.html', 
                           inscricoes=inscricoes, 
                           produtos=produtos,
                           saidas=saidas,
                           total_inscritos=total_inscritos,
                           valor_arrecadado=valor_arrecadado,
                           valor_a_receber=valor_a_receber,
                           total_saidas=total_saidas,
                           saldo_caixa=saldo_caixa,
                           meses_disponiveis=meses_disponiveis,
                           qtd_sem_pagamento=sum(1 for i in inscricoes if not i.pagou_alguma_parcela),
                           qtd_sem_pag_confirmaram=sum(1 for i in inscricoes if not i.pagou_alguma_parcela and i.confirmacao_presenca == 'Sim'),
                           qtd_sem_pag_aguardando=sum(1 for i in inscricoes if not i.pagou_alguma_parcela and i.confirmacao_presenca == 'Aguardando'),
                           qtd_sem_pag_nao_vao=sum(1 for i in inscricoes if not i.pagou_alguma_parcela and i.confirmacao_presenca == 'Não'),
                           qtd_pago_total=sum(1 for i in inscricoes if i.parcelas and all(p.status_parcela == 'Pago' for p in i.parcelas)),
                           qtd_pago_parcial=sum(1 for i in inscricoes if i.pagou_alguma_parcela and not all(p.status_parcela == 'Pago' for p in i.parcelas)),
                           total_para_confirmar=len(inscricoes_para_confirmar()),
                           congregacoes=lista_congregacoes(inscricoes),
                           checkin_presentes=sum(1 for i in inscricoes if i.checkin_em and not i.sinalizada_exclusao),
                           checkin_esperados=sum(1 for i in inscricoes if not i.sinalizada_exclusao),
                           total_sinalizadas=sum(1 for i in inscricoes if i.sinalizada_exclusao),
                           evento_nome=EVENTO_NOME,
                           evento_data=EVENTO_DATA,
                           hoje=date.today())

@bp.route('/admin/produto/editar/<int:id>', methods=['POST'])
def editar_produto(id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
    
    produto = Produto.query.get_or_404(id)
    produto.nome = request.form.get('nome')
    produto.valor = float(request.form.get('valor'))
    produto.vagas_totais = int(request.form.get('vagas_totais'))
    
    db.session.commit()
    flash(f'Produto {produto.nome} atualizado com sucesso!', 'success')
    return redirect(url_for('main.admin'))

@bp.route('/admin/pagar_parcela/<int:id>', methods=['POST'])
def pagar_parcela(id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
    
    parcela = ParcelaPagamento.query.get_or_404(id)
    parcela.status_parcela = 'Pago'
    
    inscricao = parcela.inscricao
    todas_parcelas = inscricao.parcelas
    pagas = [p for p in todas_parcelas if p.status_parcela == 'Pago']
    
    if len(pagas) == len(todas_parcelas):
        inscricao.status_geral = 'Pago Total'
        try:
            from whatsapp import send_message, send_file_by_upload
            from fpdf import FPDF
            import io
            
            # Gerar o PDF de Comprovante de Inscrição Efetivada (Ticket)
            class TicketPDF(FPDF):
                def header(self):
                    self.set_font("helvetica", "B", 22)
                    self.set_text_color(255, 140, 0) # Laranja
                    self.cell(0, 15, "INSCRIÇÃO EFETIVADA COM SUCESSO!", new_x="LMARGIN", new_y="NEXT", align="C")
                    self.set_font("helvetica", "", 12)
                    self.set_text_color(100, 100, 100)
                    self.cell(0, 10, "Este é o seu COMPROVANTE OFICIAL PARA ENTRADA NO EVENTO.", new_x="LMARGIN", new_y="NEXT", align="C")
                    self.ln(10)
                    self.set_draw_color(255, 140, 0)
                    self.set_line_width(1)
                    self.line(10, self.get_y(), 200, self.get_y())
                    self.ln(10)

            pdf = TicketPDF()
            pdf.add_page()
            
            # Detalhes do Ingresso
            pdf.set_font("helvetica", "B", 16)
            pdf.set_text_color(20, 30, 50)
            pdf.cell(0, 10, "Detalhes do Casal", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.ln(5)
            
            pdf.set_font("helvetica", "B", 14)
            pdf.cell(0, 8, f"Responsável: {inscricao.nome_completo}", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.cell(0, 8, f"Cônjuge: {inscricao.nome_conjuge}", new_x="LMARGIN", new_y="NEXT", align="C")
            
            pdf.ln(10)
            pdf.set_font("helvetica", "", 12)
            pdf.set_text_color(100, 100, 100)
            pdf.cell(0, 8, f"Produto Adquirido: {inscricao.tipo_inscricao.replace('_', ' + ').title()}", new_x="LMARGIN", new_y="NEXT", align="C")
            pdf.cell(0, 8, f"Status do Pagamento: PAGO TOTAL", new_x="LMARGIN", new_y="NEXT", align="C")
            
            pdf_bytes = pdf.output(dest='S')
            
            from whatsapp import upload_media, send_template
            media_id = upload_media(bytes(pdf_bytes), "Comprovante_Ingresso_DEFAD.pdf", "application/pdf")
            
            if media_id:
                components = [
                    {
                        "type": "header",
                        "parameters": [
                            {
                                "type": "document",
                                "document": {
                                    "id": media_id,
                                    "filename": "Comprovante_Ingresso_DEFAD.pdf"
                                }
                            }
                        ]
                    },
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "parameter_name": "nome_inscrito", "text": str(inscricao.nome_completo)},
                            {"type": "text", "parameter_name": "nome_evento", "text": "Jantar de Casais DEFAD"}
                        ]
                    }
                ]
                send_template(inscricao.telefone, "inscricao_finalizada", components=components)
            else:
                print("Falha ao fazer upload do PDF. O template não foi enviado.")
        except Exception as e:
            print("Erro ao enviar Comprovante WhatsApp:", e)
            
    elif len(pagas) > 0:
        inscricao.status_geral = 'Pago Parcial'
        try:
            from whatsapp import send_template
            
            lista_parcelas_str = ""
            for p in todas_parcelas:
                icone = "✅" if p.status_parcela == "Pago" else "⏳"
                lista_parcelas_str += f"{icone} {p.numero_parcela}x - R$ {p.valor_parcela:.2f} ({p.status_parcela}), "
            
            lista_parcelas_str = lista_parcelas_str.strip(', ')
            
            components = [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "parameter_name": "nome_inscrito", "text": str(inscricao.nome_completo)},
                        {"type": "text", "parameter_name": "parcelas_pagas_agora", "text": str(parcela.numero_parcela)},
                        {"type": "text", "parameter_name": "lista_parcelas", "text": lista_parcelas_str}
                    ]
                }
            ]
            
            send_template(inscricao.telefone, "parcelas_pagas", components=components)
        except Exception as e:
            print("Erro ao enviar recibo parcial WhatsApp:", e)
            
    db.session.commit()
    
    flash(f'Parcela {parcela.numero_parcela} de {inscricao.nome_completo} confirmada!', 'success')
    return redirect(url_for('main.admin'))

@bp.route('/admin/rodar_cobrancas', methods=['POST'])
def admin_rodar_cobrancas():
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
    
    try:
        # Import the function from app.py
        # To avoid circular imports, we can run it safely here
        import sys
        import os
        sys.path.append(os.path.dirname(__file__))
        from app import logica_cobranca
        from threading import Thread
        from flask import current_app
        
        app_context = current_app._get_current_object()
        
        def run_in_background(app):
            with app.app_context():
                logica_cobranca()
                
        Thread(target=run_in_background, args=(app_context,)).start()
        
        flash('A rotina de cobranças diárias foi iniciada em segundo plano! Todas as parcelas vencidas serão notificadas em instantes.', 'success')
    except Exception as e:
        flash(f'Erro ao rodar cobranças: {e}', 'danger')
        
    return redirect(url_for('main.admin'))

@bp.route('/api/cron/rodar_cobrancas/<token>', methods=['GET'])
def api_cron_cobrancas(token):
    # Token de segurança simples para evitar acessos não autorizados
    # O ideal é colocar no .env como CRON_SECRET, mas para simplificar vamos usar um fixo forte
    import os
    secret = os.environ.get('CRON_SECRET', 'defad_cron_secreto_998877')
    
    if token != secret:
        return 'Unauthorized', 401
        
    try:
        import sys
        if os.path.dirname(__file__) not in sys.path:
            sys.path.append(os.path.dirname(__file__))
        from app import logica_cobranca
        from threading import Thread
        from flask import current_app
        
        app_context = current_app._get_current_object()
        
        def run_in_background(app):
            with app.app_context():
                logica_cobranca()
                
        Thread(target=run_in_background, args=(app_context,)).start()
        
        return 'Cobranças rodadas em segundo plano com sucesso', 200
    except Exception as e:
        return f'Erro: {e}', 500

@bp.route('/admin/cobrar_manual/<int:id>', methods=['POST'])
def cobrar_manual(id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
        
    inscricao = Inscricao.query.get_or_404(id)
    
    # Pega parcelas pendentes
    parcelas = [p for p in inscricao.parcelas if p.status_parcela == 'Pendente']
    if not parcelas:
        flash(f'Inscrição de {inscricao.nome_completo} não tem parcelas pendentes.', 'error')
        return redirect(url_for('main.admin'))
        
    p = parcelas[0] # cobra a próxima pendente
    telefone = inscricao.telefone
    
    try:
        import requests
        from whatsapp import send_message, send_template, upload_media
        import urllib.parse
        
        pix_encoded = urllib.parse.quote(p.chave_pix_copia_cola)
        qr_url = f"https://api.qrserver.com/v1/create-qr-code/?size=300x300&data={pix_encoded}"
        
        # Meta API muitas vezes rejeita links de imagem em templates se não terminarem com extensão válida.
        # Por isso, baixamos a imagem e fazemos o upload manualmente.
        qr_response = requests.get(qr_url)
        media_id = upload_media(qr_response.content, "qrcode.png", "image/png")
        
        components = [
            {
                "type": "header",
                "parameters": [
                    {
                        "type": "image",
                        "image": {
                            "id": media_id
                        } if media_id else {
                            "link": qr_url
                        }
                    }
                ]
            },
            {
                "type": "body",
                "parameters": [
                    {"type": "text", "parameter_name": "nome_inscrito", "text": str(inscricao.nome_completo)},
                    {"type": "text", "parameter_name": "numero_parcela", "text": str(p.numero_parcela)},
                    {"type": "text", "parameter_name": "valor_parcela", "text": f"{p.valor_parcela:.2f}"},
                    {"type": "text", "parameter_name": "nome_evento", "text": "Jantar de Casais DEFAD"},
                    {"type": "text", "parameter_name": "data_vencimento", "text": p.data_vencimento.strftime('%d/%m/%Y')},
                    {"type": "text", "parameter_name": "link_whatsapp", "text": "responda esta mensagem"}
                ]
            }
        ]
        
        send_template(telefone, "cobranca_parcela", components=components)
        
        inscricao.data_ultima_cobranca = date.today()
        db.session.commit()
        
        flash(f'Cobrança manual enviada para {inscricao.nome_completo} com sucesso!', 'success')
    except Exception as e:
        print("Erro ao enviar cobrança manual:", e)
        flash('Erro ao enviar cobrança manual pelo WhatsApp.', 'error')
        
    return redirect(url_for('main.admin'))

# ---------------------------------------------------------------------------
# CONFIRMAÇÃO DE PRESENÇA (inscritos que ainda não pagaram nenhuma parcela)
# ---------------------------------------------------------------------------
# Template da Meta "status_inscricao_jantar" (categoria Utilidade, pt_BR, parâmetros nomeados),
# com 2 botões de RESPOSTA RÁPIDA: "Sim, manter inscrição" (índice 0) e "Não, cancelar inscrição" (índice 1).
TEMPLATE_CONFIRMACAO = os.environ.get('TEMPLATE_CONFIRMACAO', 'status_inscricao_jantar')
EVENTO_NOME = os.environ.get('EVENTO_NOME', 'Jantar de Casais')
EVENTO_DATA = os.environ.get('EVENTO_DATA', '28/11')
PAYLOAD_SIM = 'PRESENCA_SIM'
PAYLOAD_NAO = 'PRESENCA_NAO'


def inscricoes_para_confirmar():
    """Inscritos sem nenhuma parcela paga e que ainda não responderam a confirmação."""
    return [
        i for i in Inscricao.query.order_by(Inscricao.id).all()
        if not i.pagou_alguma_parcela and i.confirmacao_presenca not in ('Sim', 'Não')
    ]


def enviar_confirmacao_presenca(inscricao):
    """Envia o template com os botões Sim/Não. Retorna True se a Meta aceitou o envio."""
    from whatsapp import send_template
    components = [
        {
            "type": "body",
            "parameters": [
                {"type": "text", "parameter_name": "nome_inscrito", "text": str(inscricao.nome_completo)},
                {"type": "text", "parameter_name": "numero_inscricao", "text": str(inscricao.id)},
                {"type": "text", "parameter_name": "nome_evento", "text": EVENTO_NOME},
                {"type": "text", "parameter_name": "data_evento", "text": EVENTO_DATA},
            ]
        },
        # O payload de cada botão leva o ID da inscrição, para identificar a resposta com segurança
        {"type": "button", "sub_type": "quick_reply", "index": "0",
         "parameters": [{"type": "payload", "payload": f"{PAYLOAD_SIM}_{inscricao.id}"}]},
        {"type": "button", "sub_type": "quick_reply", "index": "1",
         "parameters": [{"type": "payload", "payload": f"{PAYLOAD_NAO}_{inscricao.id}"}]},
    ]
    resposta = send_template(inscricao.telefone, TEMPLATE_CONFIRMACAO, components=components)
    if resposta:
        inscricao.confirmacao_presenca = 'Aguardando'
        inscricao.confirmacao_enviada_em = datetime.now()
        db.session.commit()
        return True
    return False


def logica_confirmacao_presenca():
    import time
    alvos = inscricoes_para_confirmar()
    enviados, falhas = 0, []
    for i in alvos:
        if enviar_confirmacao_presenca(i):
            enviados += 1
        else:
            falhas.append(f"#{i.id} {i.nome_completo}")
        time.sleep(0.3)  # não estourar o limite de envio da Meta
    print(f"Confirmação de presença: {enviados} enviada(s), {len(falhas)} falha(s). {', '.join(falhas)}")
    return enviados, falhas


def registrar_resposta_presenca(inscricao, resposta, phone_number):
    """Grava a resposta Sim/Não e responde ao inscrito (janela de 24h aberta pela resposta)."""
    from whatsapp import send_message
    inscricao.confirmacao_presenca = resposta
    inscricao.confirmacao_respondida_em = datetime.now()
    inscricao.sinalizada_exclusao = (resposta == 'Não')
    db.session.commit()
    print(f"Confirmação de presença: #{inscricao.id} {inscricao.nome_completo} respondeu {resposta}")

    if resposta == 'Sim':
        send_message(phone_number, f"Que bom, {inscricao.nome_completo}! Sua presença no {EVENTO_NOME} do dia {EVENTO_DATA} está confirmada. 🙏\n"
                                   "Para garantir sua vaga, não esqueça de efetuar o pagamento. Em caso de dúvidas, é só responder esta mensagem.")
    else:
        send_message(phone_number, f"Tudo bem, {inscricao.nome_completo}. Registramos que vocês não vão participar do {EVENTO_NOME} e sua inscrição será cancelada.\n"
                                   "Se mudar de ideia, é só responder esta mensagem.")


def buscar_inscricao_por_telefone(phone_number, apenas_aguardando=False):
    phone_last8 = ''.join(c for c in str(phone_number) if c.isdigit())[-8:]
    for i in Inscricao.query.order_by(Inscricao.id.desc()).all():
        if apenas_aguardando and i.confirmacao_presenca != 'Aguardando':
            continue
        if phone_last8 and phone_last8 in ''.join(c for c in str(i.telefone) if c.isdigit()):
            return i
    return None


def tratar_botao_presenca(message, phone_number):
    """Retorna True se a mensagem era uma resposta ao template de confirmação de presença."""
    botao = message.get('button', {}) or {}
    payload = (botao.get('payload') or '').upper()
    texto = (botao.get('text') or '').strip().upper()

    inscricao, resposta = None, None
    if payload.startswith(PAYLOAD_SIM) or payload.startswith(PAYLOAD_NAO):
        resposta = 'Sim' if payload.startswith(PAYLOAD_SIM) else 'Não'
        id_txt = payload.rsplit('_', 1)[-1]
        if id_txt.isdigit():
            inscricao = Inscricao.query.get(int(id_txt))
        if not inscricao:
            inscricao = buscar_inscricao_por_telefone(phone_number)
    elif texto.startswith(('SIM', 'NÃO', 'NAO')):
        # Fallback: botão sem payload conhecido -> usa o telefone de quem está aguardando resposta
        inscricao = buscar_inscricao_por_telefone(phone_number, apenas_aguardando=True)
        if not inscricao:
            return False
        resposta = 'Sim' if texto.startswith('SIM') else 'Não'
    else:
        return False

    if inscricao:
        registrar_resposta_presenca(inscricao, resposta, phone_number)
    else:
        print(f"Resposta de presença de {phone_number} sem inscrição correspondente (payload={payload}).")
    return True


@bp.route('/admin/enviar_confirmacao_presenca', methods=['POST'])
def admin_enviar_confirmacao_presenca():
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))

    total = len(inscricoes_para_confirmar())
    if not total:
        flash('Nenhum inscrito sem pagamento aguardando confirmação de presença.', 'error')
        return redirect(url_for('main.admin'))

    from threading import Thread
    app_obj = current_app._get_current_object()

    def run_in_background(app):
        with app.app_context():
            logica_confirmacao_presenca()

    Thread(target=run_in_background, args=(app_obj,)).start()
    flash(f'Enviando a pergunta de confirmação de presença para {total} inscrito(s) sem pagamento. '
          'As respostas aparecerão na coluna "Status Geral".', 'success')
    return redirect(url_for('main.admin'))


@bp.route('/admin/confirmacao_presenca/<int:id>', methods=['POST'])
def admin_confirmacao_individual(id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
    inscricao = Inscricao.query.get_or_404(id)
    if enviar_confirmacao_presenca(inscricao):
        flash(f'Pergunta de confirmação enviada para {inscricao.nome_completo}.', 'success')
    else:
        flash(f'Falha ao enviar a confirmação para {inscricao.nome_completo}. Veja o meta_errors.log.', 'error')
    return redirect(url_for('main.admin'))


@bp.route('/admin/remover_sinalizacao/<int:id>', methods=['POST'])
def admin_remover_sinalizacao(id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
    inscricao = Inscricao.query.get_or_404(id)
    inscricao.sinalizada_exclusao = False
    inscricao.confirmacao_presenca = None
    db.session.commit()
    flash(f'Sinalização de retirada removida de {inscricao.nome_completo}.', 'success')
    return redirect(url_for('main.admin'))

STATUS_EXPORT = {'todos': 'Todos', 'pago': 'Pago Total', 'parcial': 'Pago Parcial', 'pendente': 'Pendente (nenhuma parcela paga)'}
TIPO_EXPORT = {'todos': 'Todos', 'jantar': 'Jantar', 'jantar_hotel': 'Jantar + Hotel'}
ORDEM_CONGREGACOES = ['Templo Central', 'Área 1', 'Área 2', 'Área 3', 'Área 4', 'Área 5', 'Área 6', 'Área 7',
                      'Campo', 'Outra Denominação', 'Não Evangélico']


def lista_congregacoes(inscricoes):
    """Congregações/áreas existentes nas inscrições, na ordem do formulário (outras no fim, em ordem alfabética)."""
    existentes = {(i.local_congregacao or '').strip() for i in inscricoes if (i.local_congregacao or '').strip()}
    ordem = [c for c in ORDEM_CONGREGACOES if c in existentes]
    return ordem + sorted(existentes - set(ordem), key=str.upper)


def status_pagamento(inscricao):
    """'pago', 'parcial' ou 'pendente', calculado pelas parcelas (mesma regra dos cards do painel)."""
    pagas = [p for p in inscricao.parcelas if p.status_parcela == 'Pago']
    if not pagas:
        return 'pendente'
    return 'pago' if len(pagas) == len(inscricao.parcelas) else 'parcial'


def tipo_export(inscricao):
    return 'jantar_hotel' if 'HOTEL' in (inscricao.tipo_inscricao or '').upper() else 'jantar'


# ---------------------------------------------------------------------------
# INFORMAÇÕES DE LOGÍSTICA DO JANTAR (template info_logistica_jantar_casais)
# ---------------------------------------------------------------------------
TEMPLATE_LOGISTICA = os.environ.get('TEMPLATE_LOGISTICA', 'info_logistica_jantar_casais')

# Cópia do texto aprovado na Meta, só para a prévia no painel ({{1}} = nome do casal).
TEXTO_LOGISTICA = """*Informações: Jantar de Casais*

Olá, {{1}}. Seguem as informações referentes à sua inscrição no Jantar de Casais:

*Data:* 28/11 (sábado)
*Local:* Garden Hotel – Rua Eng. José Bezerra, 400, Mirante, Campina Grande – PB

*Estacionamento:*
Disponível a partir das 17h30. Valor: R$ 10,00 (pagamento na entrada, preferencialmente em espécie para facilitar o fluxo).

*Programação:*
- 18h às 18h30: Recepção, identificação dos casais, café de boas-vindas e fotos
- 18h30: Entrada no auditório
- 18h45: Início da programação (louvor, palestra e renovação de votos)
- 20h30: Jantar
- 22h30: Encerramento

*Orientações:*
Recomendamos chegar com antecedência, considerando a abertura do estacionamento e o horário de início das atividades."""


def formatar_whatsapp(texto):
    """Mostra *negrito* do WhatsApp como negrito na prévia (texto escapado antes)."""
    import re
    from markupsafe import Markup, escape
    return Markup(re.sub(r'\*([^*\n]+)\*', r'<b>\1</b>', str(escape(texto))))


def primeiro_nome(nome):
    partes = (nome or '').strip().split()
    if not partes:
        return ''
    n = partes[0]
    return n.capitalize() if n.isupper() or n.islower() else n


def nome_casal(inscricao):
    """Ex.: 'Áquila e Sanny' (primeiro nome do titular e do cônjuge)."""
    nomes = [n for n in (primeiro_nome(inscricao.nome_completo), primeiro_nome(inscricao.nome_conjuge)) if n]
    return ' e '.join(nomes)


TEXTO_HOSPEDAGEM = """*Informações de Hospedagem*

Olá, {{1}}. Seguem as políticas e o regulamento do hotel referentes à sua reserva de hospedagem:

*Horários e Recepção:*
- Check-in: a partir das 15h | Check-out: até as 12h
- Documentação: obrigatório documento original com foto de todos os hóspedes.
- Menores de 18 anos: apenas com pais ou responsável legal (obrigatório RG ou Certidão de Nascimento).
- Estacionamento: R$ 10,00 por período de 24h.

*Convivência e Estrutura:*
- Visitantes: acesso de não-hóspedes aos quartos e lazer por R$ 70,00/pessoa (valor sujeito a alteração)
(...)
- Lavanderia: 08h às 16h.
- Adicionais: secadores e redes conforme disponibilidade (não há ferro de passar).
- Enxoval: consulte valores para peças extras."""

# Cada disparo: template da Meta, coluna que guarda quando foi enviado, quem recebe e texto da prévia.
CAMPANHAS = {
    'logistica': {
        'titulo': 'Informações do Jantar',
        'template': TEMPLATE_LOGISTICA,
        'campo': 'info_logistica_enviada_em',
        'somente_hotel': False,
        'criterio_padrao': 'pago',
        'texto': TEXTO_LOGISTICA,
        'texto_parcial': False,
    },
    'hospedagem': {
        'titulo': 'Informações de Hospedagem (Hotel)',
        'template': os.environ.get('TEMPLATE_HOSPEDAGEM', 'info_hospedagem_hotel_evento'),
        'campo': 'info_hospedagem_enviada_em',
        'somente_hotel': True,
        'criterio_padrao': 'todos',
        'texto': TEXTO_HOSPEDAGEM,
        'texto_parcial': True,  # o print do template não mostrava o texto inteiro
    },
}
CRITERIOS = {
    'pago': ('Somente quem pagou tudo', ('pago',)),
    'pago_parcial': ('Pagos e parciais', ('pago', 'parcial')),
    'todos': ('Todos (inclusive quem não pagou)', ('pago', 'parcial', 'pendente')),
}


def destinatarios_campanha(chave, criterio):
    camp = CAMPANHAS[chave]
    aceitos = CRITERIOS[criterio][1]
    alvos = [
        i for i in Inscricao.query.all()
        if not i.sinalizada_exclusao
        and not getattr(i, camp['campo'])
        and status_pagamento(i) in aceitos
        and (not camp['somente_hotel'] or tipo_export(i) == 'jantar_hotel')
    ]
    return sorted(alvos, key=lambda i: (i.nome_completo or '').strip().upper())


def destinatarios_logistica(incluir_parcial=False):
    return destinatarios_campanha('logistica', 'pago_parcial' if incluir_parcial else 'pago')


def logica_envio_campanha(chave, ids):
    import time
    from whatsapp import send_template
    camp = CAMPANHAS[chave]
    enviados, falhas = 0, []
    for inscricao_id in ids:
        i = db.session.get(Inscricao, inscricao_id)
        if not i or getattr(i, camp['campo']):
            continue  # evita mandar duas vezes para o mesmo casal
        components = [{"type": "body", "parameters": [{"type": "text", "text": nome_casal(i)}]}]
        if send_template(i.telefone, camp['template'], components=components):
            setattr(i, camp['campo'], datetime.now())
            db.session.commit()
            enviados += 1
        else:
            falhas.append(f"#{i.id} {i.nome_completo}")
        time.sleep(0.3)
    print(f"{camp['titulo']}: {enviados} enviada(s), {len(falhas)} falha(s). {', '.join(falhas)}")


def logica_envio_logistica(ids):
    logica_envio_campanha('logistica', ids)


@bp.route('/admin/disparo/<chave>')
def admin_disparo(chave):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
    if chave not in CAMPANHAS:
        return redirect(url_for('main.admin'))
    camp = CAMPANHAS[chave]
    criterio = request.args.get('criterio') or camp['criterio_padrao']
    if criterio not in CRITERIOS:
        criterio = camp['criterio_padrao']
    alvos = destinatarios_campanha(chave, criterio)
    ja_enviados = sorted([i for i in Inscricao.query.all() if getattr(i, camp['campo'])],
                         key=lambda i: getattr(i, camp['campo']), reverse=True)
    exemplo = nome_casal(alvos[0]) if alvos else 'João e Maria'
    return render_template('info_logistica.html',
                           chave=chave, camp=camp, criterio=criterio, criterios=CRITERIOS,
                           alvos=alvos, ja_enviados=ja_enviados,
                           nome_casal=nome_casal, status_pagamento=status_pagamento,
                           data_envio=lambda i: getattr(i, camp['campo']),
                           texto_exemplo=formatar_whatsapp(camp['texto'].replace('{{1}}', exemplo)),
                           template_nome=camp['template'])


@bp.route('/admin/disparo/<chave>/enviar', methods=['POST'])
def admin_disparo_enviar(chave):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
    if chave not in CAMPANHAS:
        return redirect(url_for('main.admin'))
    camp = CAMPANHAS[chave]
    criterio = request.form.get('criterio') if request.form.get('criterio') in CRITERIOS else camp['criterio_padrao']
    ids = [i.id for i in destinatarios_campanha(chave, criterio)]
    if not ids:
        flash('Nenhum inscrito para receber esta mensagem.', 'error')
        return redirect(url_for('main.admin_disparo', chave=chave, criterio=criterio))

    from threading import Thread
    app_obj = current_app._get_current_object()

    def run_in_background(app):
        with app.app_context():
            logica_envio_campanha(chave, ids)

    Thread(target=run_in_background, args=(app_obj,)).start()
    flash(f"Enviando \"{camp['titulo']}\" para {len(ids)} casal(is). Atualize esta página em 1 minuto para ver o andamento.", 'success')
    return redirect(url_for('main.admin_disparo', chave=chave, criterio=criterio))


@bp.route('/admin/info_logistica')
def admin_info_logistica():
    # Endereço antigo: mantém funcionando
    return redirect(url_for('main.admin_disparo', chave='logistica',
                            criterio='pago_parcial' if request.args.get('incluir_parcial') == '1' else None))


# ---------------------------------------------------------------------------
# CHECK-IN NA CHEGADA AO EVENTO
# ---------------------------------------------------------------------------
def inscricoes_esperadas():
    """Casais esperados no evento: todos, menos quem respondeu que não vai."""
    return [i for i in Inscricao.query.all() if not i.sinalizada_exclusao]


def resumo_checkin():
    esperadas = inscricoes_esperadas()
    return {'presentes': sum(1 for i in esperadas if i.checkin_em), 'esperados': len(esperadas)}


@bp.route('/admin/checkin/<int:id>', methods=['POST'])
def admin_checkin(id):
    from flask import jsonify
    if not session.get('admin_logged_in'):
        return jsonify({'erro': 'Sessão expirada. Faça login novamente.'}), 401
    inscricao = Inscricao.query.get_or_404(id)
    # Sem "acao", alterna; com acao=entrada/desfazer, aplica (evita desmarcar sem querer com 2 aparelhos)
    acao = (request.get_json(silent=True) or {}).get('acao') or request.form.get('acao')
    if acao == 'entrada' or (acao is None and not inscricao.checkin_em):
        if not inscricao.checkin_em:
            inscricao.checkin_em = datetime.now()
    else:
        inscricao.checkin_em = None
    db.session.commit()
    return jsonify({
        'id': inscricao.id,
        'presente': bool(inscricao.checkin_em),
        'hora': inscricao.checkin_em.strftime('%H:%M') if inscricao.checkin_em else None,
        **resumo_checkin(),
    })


@bp.route('/admin/checkin/estado')
def admin_checkin_estado():
    """Estado atual de todos os check-ins (para sincronizar vários aparelhos na recepção)."""
    from flask import jsonify
    if not session.get('admin_logged_in'):
        return jsonify({'erro': 'Sessão expirada. Faça login novamente.'}), 401
    return jsonify({
        'checkins': {str(i.id): i.checkin_em.strftime('%H:%M') for i in Inscricao.query.filter(Inscricao.checkin_em.isnot(None)).all()},
        **resumo_checkin(),
    })


@bp.route('/admin/recepcao')
def admin_recepcao():
    """Tela leve para a recepção (celular): busca por nome/telefone e botão de chegada."""
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
    casais = sorted(inscricoes_esperadas(), key=lambda i: (i.nome_completo or '').strip().upper())
    return render_template('recepcao.html', casais=casais, status_pagamento=status_pagamento, **resumo_checkin())


@bp.route('/admin/backup')
def admin_backup():
    """Baixa um .zip com o banco completo (SQLite) e planilhas CSV de todas as tabelas."""
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))

    import csv, io, sqlite3, tempfile, zipfile
    from flask import send_file

    agora = datetime.now()
    caminho_db = db.engine.url.database
    if caminho_db and not os.path.isabs(caminho_db):
        caminho_db = os.path.join(current_app.instance_path, caminho_db)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        # 1) Cópia consistente do banco (API de backup do SQLite, segura com o sistema rodando)
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp:
            tmp_path = tmp.name
        try:
            origem = sqlite3.connect(caminho_db)
            destino = sqlite3.connect(tmp_path)
            with destino:
                origem.backup(destino)
            destino.close()
            origem.close()
            z.write(tmp_path, 'database.db')
        finally:
            os.remove(tmp_path)

        # 2) Uma planilha CSV por tabela (abre no Excel: separador ";" e acentos corretos)
        con = sqlite3.connect(caminho_db)
        tabelas = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        resumo = []
        for t in tabelas:
            cur = con.execute(f'SELECT * FROM "{t}"')
            cols = [c[0] for c in cur.description]
            linhas = cur.fetchall()
            out = io.StringIO()
            w = csv.writer(out, delimiter=';')
            w.writerow(cols)
            w.writerows(linhas)
            z.writestr(f'{t}.csv', '﻿' + out.getvalue())
            resumo.append(f'- {t}.csv: {len(linhas)} registro(s)')
        con.close()

        z.writestr('LEIA-ME.txt',
                   f"Backup do sistema DEFAD - Jantar de Casais\n"
                   f"Gerado em {agora.strftime('%d/%m/%Y às %H:%M')}\n\n"
                   "- database.db: banco completo (SQLite). Abre com o 'DB Browser for SQLite' e permite\n"
                   "  restaurar o sistema (copiar para /data/database.db no servidor).\n"
                   + '\n'.join(resumo) + "\n\n"
                   "Os arquivos .csv abrem no Excel/Google Planilhas (separador ponto e vírgula).\n"
                   "Contém dados pessoais (nomes, telefones, CPF): guarde em local seguro.\n")

    buf.seek(0)
    return send_file(buf, mimetype='application/zip', as_attachment=True,
                     download_name=f"backup_defad_{agora.strftime('%Y-%m-%d_%H%M')}.zip")


@bp.route('/admin/exportar_pdf')
def exportar_pdf():
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))

    from fpdf import FPDF
    from fpdf.fonts import FontFace
    from flask import send_file
    import io

    status = request.args.get('status', 'todos')
    tipo = request.args.get('tipo', 'todos')
    congregacao = (request.args.get('congregacao') or 'todos').strip()
    if status not in STATUS_EXPORT:
        status = 'todos'
    if tipo not in TIPO_EXPORT:
        tipo = 'todos'

    def txt(v):
        return str(v or '').strip().encode('latin-1', 'replace').decode('latin-1')

    def moeda(v):
        return f"R$ {v:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')

    inscricoes = [
        i for i in Inscricao.query.all()
        if (status == 'todos' or status_pagamento(i) == status)
        and (tipo == 'todos' or tipo_export(i) == tipo)
        and (congregacao == 'todos' or (i.local_congregacao or '').strip() == congregacao)
    ]
    inscricoes.sort(key=lambda i: (i.nome_completo or '').strip().upper())

    rotulo_status = {'pago': 'Pago Total', 'parcial': 'Pago Parcial', 'pendente': 'Pendente'}
    total_pago = sum(p.valor_parcela for i in inscricoes for p in i.parcelas if p.status_parcela == 'Pago')
    total_aberto = sum(p.valor_parcela for i in inscricoes for p in i.parcelas if p.status_parcela != 'Pago')
    agora = datetime.now()
    filtro = f"Status: {STATUS_EXPORT[status]}  |  Tipo: {TIPO_EXPORT[tipo]}  |  Congregação/Área: {'Todas' if congregacao == 'todos' else congregacao}  |  Gerado em {agora.strftime('%d/%m/%Y às %H:%M')}"

    class PDF(FPDF):
        def header(self):
            self.set_font("helvetica", "B", 15)
            self.cell(0, 9, txt(f"Relatório de Inscritos - {EVENTO_NOME} DEFAD"), new_x="LMARGIN", new_y="NEXT", align="C")
            self.set_font("helvetica", "", 10)
            self.set_text_color(90, 90, 90)
            self.cell(0, 6, txt(filtro), new_x="LMARGIN", new_y="NEXT", align="C")
            self.set_text_color(0, 0, 0)
            self.ln(3)

        def footer(self):
            self.set_y(-12)
            self.set_font("helvetica", "I", 8)
            self.set_text_color(120, 120, 120)
            self.cell(0, 8, f"Página {self.page_no()}/{{nb}}", align="C")

    pdf = PDF(orientation="L", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_fill_color(255, 237, 213)
    pdf.set_font("helvetica", "B", 11)
    resumo = f"{len(inscricoes)} inscrição(ões)  |  Pago: {moeda(total_pago)}  |  Em aberto: {moeda(total_aberto)}"
    pdf.cell(0, 10, txt(resumo), align="C", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    if not inscricoes:
        pdf.set_font("helvetica", "", 11)
        pdf.cell(0, 10, txt("Nenhuma inscrição encontrada com esses filtros."), align="C")
    else:
        pdf.set_font("helvetica", "", 8)
        pdf.set_fill_color(245, 245, 245)
        cabecalho = FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=(31, 41, 55))
        with pdf.table(
            col_widths=(12, 72, 40, 30, 24, 20, 22, 22, 22, 13),
            text_align=("CENTER", "LEFT", "LEFT", "CENTER", "CENTER", "CENTER", "CENTER", "RIGHT", "RIGHT", "CENTER"),
            headings_style=cabecalho,
            cell_fill_mode="ROWS",
            line_height=5,
        ) as table:
            table.row([txt(h) for h in ("Inscr.", "Casal", "Congregação", "WhatsApp", "Tipo", "Data Cas.",
                                          "Status", "Pago", "Em aberto", "Parc.")])
            for i in inscricoes:
                pagas = [p for p in i.parcelas if p.status_parcela == 'Pago']
                table.row([
                    f"#{i.id}",
                    txt(f"{i.nome_completo} & {i.nome_conjuge}"),
                    txt(i.local_congregacao),
                    txt(i.telefone),
                    txt(TIPO_EXPORT[tipo_export(i)]),
                    i.data_casamento.strftime('%d/%m/%Y') if i.data_casamento else '-',
                    rotulo_status[status_pagamento(i)],
                    moeda(sum(p.valor_parcela for p in pagas)),
                    moeda(sum(p.valor_parcela for p in i.parcelas if p.status_parcela != 'Pago')),
                    f"{len(pagas)}/{len(i.parcelas)}",
                ])

    nome = 'relatorio_inscritos'
    if tipo != 'todos':
        nome += f'_{tipo}'
    if status != 'todos':
        nome += f'_{status}'
    if congregacao != 'todos':
        import unicodedata, re as _re
        slug = unicodedata.normalize('NFKD', congregacao).encode('ascii', 'ignore').decode().lower()
        nome += '_' + _re.sub(r'[^a-z0-9]+', '_', slug).strip('_')
    return send_file(io.BytesIO(bytes(pdf.output())), mimetype='application/pdf', as_attachment=True,
                     download_name=f"{nome}_{agora.strftime('%d-%m-%Y')}.pdf")

@bp.route('/admin/exportar_hotel')
def exportar_hotel():
    """Lista de hóspedes (inscrições Jantar + Hotel) para enviar ao hotel do evento."""
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))

    from fpdf import FPDF
    from fpdf.fonts import FontFace
    from flask import send_file
    import io

    def txt(v):
        # Fontes padrão do PDF usam latin-1: troca caracteres fora dele em vez de quebrar
        return str(v or '').strip().encode('latin-1', 'replace').decode('latin-1')

    def fmt_cpf(cpf):
        d = ''.join(c for c in str(cpf or '') if c.isdigit())
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}" if len(d) == 11 else (txt(cpf) or '-')

    def fmt_tel(tel):
        d = ''.join(c for c in str(tel or '') if c.isdigit())
        if d.startswith('55') and len(d) in (12, 13):
            d = d[2:]
        if len(d) == 11:
            return f"({d[:2]}) {d[2:7]}-{d[7:]}"
        if len(d) == 10:
            return f"({d[:2]}) {d[2:6]}-{d[6:]}"
        return txt(tel)

    def rotulo_pagamento(i):
        st = status_pagamento(i)
        if st == 'pago':
            return 'Pago'
        pagas = sum(1 for p in i.parcelas if p.status_parcela == 'Pago')
        return f"Parcial ({pagas}/{len(i.parcelas)})" if st == 'parcial' else 'Pendente'

    todas = [i for i in Inscricao.query.all() if 'HOTEL' in (i.tipo_inscricao or '').upper()]
    hospedes = sorted([i for i in todas if not i.sinalizada_exclusao], key=lambda i: (i.nome_completo or '').strip().upper())
    retiradas = len(todas) - len(hospedes)

    agora = datetime.now()

    class PDF(FPDF):
        def header(self):
            self.set_font("helvetica", "B", 16)
            self.cell(0, 9, txt(f"Lista de Hóspedes - {EVENTO_NOME} DEFAD"), new_x="LMARGIN", new_y="NEXT", align="C")
            self.set_font("helvetica", "", 10)
            self.set_text_color(90, 90, 90)
            self.cell(0, 6, txt(f"Evento: {EVENTO_DATA}  |  Modalidade: Jantar + Hotel  |  Gerado em {agora.strftime('%d/%m/%Y às %H:%M')}"),
                      new_x="LMARGIN", new_y="NEXT", align="C")
            self.set_text_color(0, 0, 0)
            self.ln(3)

        def footer(self):
            self.set_y(-12)
            self.set_font("helvetica", "I", 8)
            self.set_text_color(120, 120, 120)
            self.cell(0, 8, txt(f"DEFAD - {EVENTO_NOME}  |  Página {self.page_no()}/{{nb}}"), align="C")

    pdf = PDF(orientation="L", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Resumo
    pdf.set_fill_color(255, 237, 213)
    pdf.set_font("helvetica", "B", 11)
    resumo = f"Total: {len(hospedes)} casal(is)  |  {len(hospedes)} quarto(s) de casal  |  {len(hospedes) * 2} hóspede(s)"
    pdf.cell(0, 10, txt(resumo), border=0, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")
    cont = {k: sum(1 for i in hospedes if status_pagamento(i) == k) for k in ('pago', 'parcial', 'pendente')}
    pdf.set_font("helvetica", "B", 10)
    pdf.set_fill_color(243, 244, 246)
    pdf.cell(0, 8, txt(f"Pagamento:  {cont['pago']} pago(s)  |  {cont['parcial']} parcial(is)  |  {cont['pendente']} pendente(s)"),
             border=0, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    if not hospedes:
        pdf.set_font("helvetica", "", 11)
        pdf.cell(0, 10, txt("Nenhuma inscrição na modalidade Jantar + Hotel."), align="C")
    else:
        pdf.set_font("helvetica", "", 9)
        pdf.set_fill_color(245, 245, 245)
        cabecalho = FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=(194, 65, 12))
        with pdf.table(
            col_widths=(10, 58, 32, 58, 30, 22, 36, 26, 14),
            text_align=("CENTER", "LEFT", "CENTER", "LEFT", "CENTER", "CENTER", "LEFT", "CENTER", "CENTER"),
            headings_style=cabecalho,
            cell_fill_color=(245, 245, 245),
            cell_fill_mode="ROWS",
            line_height=5,
        ) as table:
            table.row([txt(h) for h in ("Nº", "Hóspede 1 (Titular)", "CPF do Titular", "Hóspede 2 (Cônjuge)",
                                          "Telefone / WhatsApp", "Data Casamento", "Congregação", "Pagamento", "Inscr.")])
            for n, i in enumerate(hospedes, start=1):
                table.row([
                    str(n),
                    txt(i.nome_completo),
                    fmt_cpf(i.cpf_responsavel),
                    txt(i.nome_conjuge),
                    fmt_tel(i.telefone),
                    i.data_casamento.strftime('%d/%m/%Y') if i.data_casamento else '-',
                    txt(i.local_congregacao),
                    rotulo_pagamento(i),
                    f"#{i.id}",
                ])

        pdf.ln(4)
        pdf.set_font("helvetica", "I", 8)
        pdf.set_text_color(100, 100, 100)
        obs = "Cada inscrição corresponde a 1 casal (2 hóspedes) em 1 quarto de casal. Lista em ordem alfabética pelo titular."
        if retiradas:
            obs += f" Não constam {retiradas} inscrição(ões) que informaram que não vão participar."
        pdf.multi_cell(0, 5, txt(obs))

    pdf_bytes = pdf.output()
    return send_file(io.BytesIO(bytes(pdf_bytes)), mimetype='application/pdf', as_attachment=True,
                     download_name=f"lista_hospedes_hotel_{agora.strftime('%d-%m-%Y')}.pdf")

@bp.route('/admin/excluir_inscricao/<int:id>', methods=['POST'])
def excluir_inscricao(id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
        
    inscricao = Inscricao.query.get_or_404(id)
    
    # Devolver vaga pro estoque
    produto = Produto.query.filter_by(nome=inscricao.tipo_inscricao).first()
    if produto and produto.vagas_ocupadas > 0:
        produto.vagas_ocupadas -= 1
        
    db.session.delete(inscricao)
    db.session.commit()
    
    flash(f"Inscrição de {inscricao.nome_completo} excluída com sucesso. A vaga foi devolvida ao estoque.", "success")
    return redirect(url_for('main.admin'))

@bp.route('/admin/editar_inscricao/<int:id>', methods=['POST'])
def editar_inscricao(id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
        
    inscricao = Inscricao.query.get_or_404(id)
    
    inscricao.nome_completo = request.form.get('nome_completo')
    inscricao.nome_conjuge = request.form.get('nome_conjuge')
    inscricao.telefone = request.form.get('telefone')
    inscricao.local_congregacao = request.form.get('local_congregacao')
    
    # CPF do titular (o campo só é enviado quando o tipo selecionado é Jantar + Hotel)
    if 'cpf_responsavel' in request.form:
        cpf_digitos = ''.join(c for c in request.form.get('cpf_responsavel', '') if c.isdigit())
        if not cpf_digitos:
            inscricao.cpf_responsavel = None
        elif len(cpf_digitos) == 11:
            inscricao.cpf_responsavel = f"{cpf_digitos[:3]}.{cpf_digitos[3:6]}.{cpf_digitos[6:9]}-{cpf_digitos[9:]}"
        else:
            flash('CPF inválido: informe os 11 dígitos. O CPF não foi alterado; os demais dados foram salvos.', 'error')

    data_casamento_str = request.form.get('data_casamento')
    if data_casamento_str:
        try:
            inscricao.data_casamento = datetime.strptime(data_casamento_str, '%Y-%m-%d').date()
        except:
            pass

    novo_tipo_inscricao = request.form.get('tipo_inscricao')
    refazer_pagamento = request.form.get('refazer_pagamento') == 'on'
    
    if novo_tipo_inscricao and novo_tipo_inscricao != inscricao.tipo_inscricao:
        refazer_pagamento = True
        old_produto = Produto.query.filter_by(nome=inscricao.tipo_inscricao).first()
        new_produto = Produto.query.filter_by(nome=novo_tipo_inscricao).first()
        
        if old_produto and old_produto.vagas_ocupadas > 0:
            old_produto.vagas_ocupadas -= 1
            
        if new_produto:
            new_produto.vagas_ocupadas += 1
            inscricao.tipo_inscricao = new_produto.nome

    if refazer_pagamento:
        new_produto = Produto.query.filter_by(nome=inscricao.tipo_inscricao).first()
        if new_produto:
            inscricao.status_geral = 'Pendente'
            
            # Deletar parcelas antigas
            ParcelaPagamento.query.filter_by(inscricao_id=inscricao.id).delete()
            
            # Criar novas parcelas
            qtd_parcelas = int(request.form.get('parcelas', 1))
            dia_vencimento = int(request.form.get('dia_vencimento', 10))
            valor_total = new_produto.valor
            valor_parcela = round(valor_total / qtd_parcelas, 2)
            hoje = date.today()
            
            for i in range(qtd_parcelas):
                mes_vencimento = hoje.month + i
                ano_vencimento = hoje.year
                while mes_vencimento > 12:
                    mes_vencimento -= 12
                    ano_vencimento += 1
                try:
                    data_venc = date(ano_vencimento, mes_vencimento, dia_vencimento)
                except ValueError:
                    prox_mes = mes_vencimento + 1
                    ano_prox = ano_vencimento
                    if prox_mes > 12:
                        prox_mes = 1
                        ano_prox += 1
                    data_venc = date(ano_prox, prox_mes, 1) - relativedelta(days=1)

                nova_parcela = ParcelaPagamento(
                    inscricao_id=inscricao.id,
                    numero_parcela=i+1,
                    valor_parcela=valor_parcela,
                    data_vencimento=data_venc,
                    chave_pix_copia_cola=generate_pix(valor_parcela)
                )
                db.session.add(nova_parcela)
            
            db.session.commit()
            
            # Gerar PDF e enviar notificação via WhatsApp
            try:
                from whatsapp import send_message, send_file_by_upload
                from fpdf import FPDF
                
                class ReceiptPDF(FPDF):
                    def header(self):
                        self.set_font("helvetica", "B", 20)
                        self.set_text_color(0, 150, 0)
                        self.cell(0, 15, "Inscrição Atualizada com Sucesso!", new_x="LMARGIN", new_y="NEXT", align="C")
                        self.set_font("helvetica", "", 12)
                        self.set_text_color(100, 100, 100)
                        self.cell(0, 10, f"Obrigado, {inscricao.nome_completo}. Sua vaga foi atualizada.", new_x="LMARGIN", new_y="NEXT", align="C")
                        self.ln(10)
                        self.set_draw_color(220, 220, 220)
                        self.line(10, self.get_y(), 200, self.get_y())
                        self.ln(10)

                pdf = ReceiptPDF()
                pdf.add_page()
                
                pdf.set_font("helvetica", "B", 14)
                pdf.set_text_color(20, 30, 50)
                pdf.cell(0, 10, "Resumo da Inscrição", new_x="LMARGIN", new_y="NEXT")
                pdf.ln(2)
                
                pdf.set_font("helvetica", "", 10)
                pdf.set_text_color(120, 120, 120)
                pdf.cell(90, 6, "Tipo", new_x="RIGHT")
                pdf.cell(90, 6, "Cônjuge", new_x="LMARGIN", new_y="NEXT")
                
                pdf.set_font("helvetica", "", 11)
                pdf.set_text_color(20, 30, 50)
                pdf.cell(90, 8, inscricao.tipo_inscricao.replace('_', ' + ').title(), new_x="RIGHT")
                pdf.cell(90, 8, inscricao.nome_conjuge, new_x="LMARGIN", new_y="NEXT")
                pdf.ln(5)
                
                pdf.set_font("helvetica", "", 10)
                pdf.set_text_color(120, 120, 120)
                pdf.cell(90, 6, "Status Geral", new_x="LMARGIN", new_y="NEXT")
                
                pdf.set_font("helvetica", "B", 11)
                pdf.set_text_color(200, 150, 0)
                pdf.cell(90, 8, "Pendente", new_x="LMARGIN", new_y="NEXT")
                pdf.ln(10)
                
                pdf.set_draw_color(220, 220, 220)
                pdf.line(10, pdf.get_y(), 200, pdf.get_y())
                pdf.ln(10)
                
                pdf.set_font("helvetica", "B", 14)
                pdf.set_text_color(20, 30, 50)
                pdf.cell(0, 10, "Novo Plano de Pagamento", new_x="LMARGIN", new_y="NEXT")
                pdf.ln(5)
                
                pdf.set_font("helvetica", "B", 10)
                pdf.set_text_color(20, 30, 50)
                pdf.cell(30, 10, "Parcela", border="T", align="C")
                pdf.cell(50, 10, "Vencimento", border="T", align="C")
                pdf.cell(50, 10, "Valor", border="T", align="C")
                pdf.cell(50, 10, "Status", border="T", align="C", new_x="LMARGIN", new_y="NEXT")
                
                pdf.set_font("helvetica", "", 10)
                pdf.set_text_color(100, 100, 100)
                for i, parc in enumerate(inscricao.parcelas):
                    pdf.cell(30, 10, f"{i+1}x", border="T", align="C")
                    pdf.cell(50, 10, parc.data_vencimento.strftime("%d/%m/%Y"), border="T", align="C")
                    pdf.cell(50, 10, f"R$ {parc.valor_parcela:.2f}", border="T", align="C")
                    pdf.cell(50, 10, "Pendente", border="T", align="C", new_x="LMARGIN", new_y="NEXT")
                    
                pdf_bytes = pdf.output(dest='S')
                
                msg = f"Olá, *{inscricao.nome_completo}*!\n\nA administração do *Jantar de Casais DEFAD* atualizou a sua inscrição.\n\n"
                msg += f"O seu ingresso é: *{inscricao.tipo_inscricao}*.\n"
                msg += "As parcelas e pagamentos foram recalculados conforme o novo plano escolhido.\n\n"
                msg += "Segue em anexo o *Comprovante Atualizado* com o novo resumo e plano de pagamento.\n"
                
                send_file_by_upload(inscricao.telefone, bytes(pdf_bytes), "Comprovante_Atualizado.pdf", "Resumo da Inscrição Atualizado")
                send_message(inscricao.telefone, msg)
                
                primeira_parcela = inscricao.parcelas[0]
                if primeira_parcela and primeira_parcela.status_parcela == 'Pendente':
                    # Re-gera o PIX para garantir
                    valor_total = sum(p.valor_parcela for p in inscricao.parcelas if p.status_parcela == 'Pendente')
                    # Apenas atualiza no banco, mas NÃO envia mensagem porque está fora da janela de 24h
                    # A cobrança será tratada pela rotina automática ou botão "Cobrar Agora"
                    
            except Exception as e:
                print("Erro ao enviar WhatsApp de atualização:", e)
    else:
        # Atualiza a data de vencimento de parcelas específicas se for o caso
        for p in inscricao.parcelas:
            nova_data_str = request.form.get(f'data_venc_parcela_{p.id}')
            if nova_data_str:
                try:
                    nova_data = datetime.strptime(nova_data_str, '%Y-%m-%d').date()
                    if nova_data != p.data_vencimento:
                        p.data_vencimento = nova_data
                except:
                    pass
            
    db.session.commit()
    flash(f'Inscrição de {inscricao.nome_completo} atualizada com sucesso!', 'success')
    return redirect(url_for('main.admin'))

@bp.route('/admin/nova_saida', methods=['POST'])
def nova_saida():
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
        
    descricao = request.form.get('descricao')
    valor_str = request.form.get('valor')
    try:
        valor = float(valor_str.replace(',', '.'))
        saida = Saida(descricao=descricao, valor=valor)
        db.session.add(saida)
        db.session.commit()
        flash('Saída registrada com sucesso!', 'success')
    except:
        flash('Erro ao registrar saída. Verifique o valor.', 'error')
        
    return redirect(url_for('main.admin'))

@bp.route('/admin/excluir_saida/<int:id>', methods=['POST'])
def excluir_saida(id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
        
    saida = Saida.query.get_or_404(id)
    db.session.delete(saida)
    db.session.commit()
    flash('Saída excluída com sucesso!', 'success')
    return redirect(url_for('main.admin'))

@bp.route('/admin/exportar_financeiro')
def exportar_financeiro():
    if not session.get('admin_logged_in'):
        return redirect(url_for('main.admin_login'))
        
    try:
        from fpdf import FPDF
    except ImportError:
        flash("Biblioteca fpdf2 não está instalada.", "error")
        return redirect(url_for('main.admin'))

    parcelas_pagas = ParcelaPagamento.query.filter_by(status_parcela='Pago').all()
    entradas = [p for p in parcelas_pagas]
    saidas = Saida.query.order_by(Saida.data_registro.desc()).all()
    
    total_entradas = sum(p.valor_parcela for p in entradas)
    total_saidas = sum(s.valor for s in saidas)
    saldo = total_entradas - total_saidas

    class PDF(FPDF):
        def header(self):
            self.set_font("helvetica", "B", 15)
            self.cell(0, 10, "Relatório Financeiro - Jantar de Casais DEFAD", new_x="LMARGIN", new_y="NEXT", align="C")
            self.ln(5)

        def footer(self):
            self.set_y(-15)
            self.set_font("helvetica", "I", 8)
            self.cell(0, 10, f"Página {self.page_no()}/{{nb}}", align="C")

    pdf = PDF()
    pdf.add_page()
    
    # Resumo
    pdf.set_font("helvetica", "B", 12)
    pdf.cell(0, 10, "Resumo Financeiro", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 10)
    pdf.cell(0, 8, f"Total de Entradas: R$ {total_entradas:.2f}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 8, f"Total de Saídas: R$ {total_saidas:.2f}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "B", 10)
    pdf.cell(0, 8, f"Saldo Final: R$ {saldo:.2f}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)

    # Entradas
    pdf.set_font("helvetica", "B", 12)
    pdf.cell(0, 10, "Entradas (Parcelas Pagas)", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "B", 10)
    pdf.cell(60, 10, "Inscrito", border=1, align="C")
    pdf.cell(30, 10, "Parcela", border=1, align="C")
    pdf.cell(40, 10, "Data Vencimento", border=1, align="C")
    pdf.cell(40, 10, "Valor", border=1, align="C", new_x="LMARGIN", new_y="NEXT")
    
    pdf.set_font("helvetica", "", 9)
    for p in entradas:
        nome = p.inscricao.nome_completo
        if len(nome) > 30: nome = nome[:27] + "..."
        pdf.cell(60, 8, nome, border=1)
        pdf.cell(30, 8, f"{p.numero_parcela}x", border=1, align="C")
        pdf.cell(40, 8, p.data_vencimento.strftime("%d/%m/%Y"), border=1, align="C")
        pdf.cell(40, 8, f"R$ {p.valor_parcela:.2f}", border=1, align="R", new_x="LMARGIN", new_y="NEXT")
        
    pdf.ln(5)
    
    # Saídas
    pdf.set_font("helvetica", "B", 12)
    pdf.cell(0, 10, "Saídas (Despesas)", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "B", 10)
    pdf.cell(100, 10, "Descrição", border=1, align="C")
    pdf.cell(40, 10, "Data", border=1, align="C")
    pdf.cell(40, 10, "Valor", border=1, align="C", new_x="LMARGIN", new_y="NEXT")
    
    pdf.set_font("helvetica", "", 9)
    for s in saidas:
        desc = s.descricao
        if len(desc) > 55: desc = desc[:52] + "..."
        pdf.cell(100, 8, desc, border=1)
        pdf.cell(40, 8, s.data_registro.strftime("%d/%m/%Y"), border=1, align="C")
        pdf.cell(40, 8, f"R$ {s.valor:.2f}", border=1, align="R", new_x="LMARGIN", new_y="NEXT")

    from flask import send_file
    import io
    pdf_bytes = pdf.output(dest='S')
    
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype='application/pdf',
        as_attachment=True,
        download_name='relatorio_financeiro.pdf'
    )

@bp.route('/webhook', methods=['GET', 'POST'])
def webhook():
    import os
    from flask import request, jsonify
    
    # Validação do webhook da Meta
    if request.method == 'GET':
        mode = request.args.get('hub.mode')
        token = request.args.get('hub.verify_token')
        challenge = request.args.get('hub.challenge')
        
        # Token de verificação definido no painel da Meta
        VERIFY_TOKEN = os.environ.get('WHATSAPP_VERIFY_TOKEN', 'defad_webhook_123')
        
        if mode and token:
            if mode == 'subscribe' and token == VERIFY_TOKEN:
                return challenge, 200
            else:
                return 'Forbidden', 403
        return 'Bad Request', 400
        
    # Recebimento de mensagens (POST)
    if request.method == 'POST':
        # Usa force=True/silent=True para garantir que pegue o JSON mesmo se os headers falharem
        body = request.get_json(force=True, silent=True)
        
        if not body:
            print("Webhook recebeu um POST, mas o corpo não é JSON válido.")
            return 'Bad Request', 400
            
        print("--- NOVO WEBHOOK RECEBIDO ---")
        import json
        print(json.dumps(body, indent=2))
        
        if body.get('object'):
            if 'entry' in body and body['entry'][0].get('changes'):
                value = body['entry'][0]['changes'][0].get('value')
                
                # Verifica se é uma mensagem (ignora status de leitura/entrega)
                if value and 'messages' in value:
                    message = value['messages'][0]
                    phone_number = message.get('from')
                    
                    # Ignorar nossas próprias mensagens ou mensagens do sistema
                    if phone_number:
                        try:
                            print(f"Recebido mensagem de: {phone_number}")
                            msg_type = message.get('type')
                            text_body = ""
                            
                            if msg_type == 'text':
                                text_body = message.get('text', {}).get('body', '')
                            elif msg_type == 'button':
                                text_body = message.get('button', {}).get('text', '') + " " + message.get('button', {}).get('payload', '')
                            elif msg_type == 'interactive':
                                inter = message.get('interactive', {})
                                if inter.get('type') == 'button_reply':
                                    text_body = inter.get('button_reply', {}).get('title', '') + " " + inter.get('button_reply', {}).get('id', '')
                            
                            text_body = text_body.upper()
                            
                            # Fallback de segurança: se não achou texto, procura na string do JSON inteiro
                            if not text_body and ('PIX' in str(message).upper() and 'COLA' in str(message).upper()):
                                text_body = 'PIX COPIA E COLA'
                            
                            from whatsapp import send_message

                            # As conversas são conduzidas pelo Hub de atendimento (bot/IA + Chatwoot).
                            # O defad só responde aos botões dos SEUS templates (tipo "button"),
                            # que o Hub deixa para o sistema que enviou o template.
                            if msg_type != 'button':
                                return jsonify({'status': 'ok'}), 200

                            # Resposta Sim/Não do template de confirmação de presença
                            if tratar_botao_presenca(message, phone_number):
                                return jsonify({'status': 'ok'}), 200

                            if 'PIX' in text_body and 'COLA' in text_body:
                                from models import Inscricao
                                phone_last8 = phone_number[-8:]
                                
                                inscricoes = Inscricao.query.all()
                                inscricao = None
                                for i in inscricoes:
                                    telefone_limpo = ''.join(c for c in str(i.telefone) if c.isdigit())
                                    if phone_last8 in telefone_limpo:
                                        inscricao = i
                                        break
                                
                                if inscricao:
                                    parcelas_pendentes = [p for p in inscricao.parcelas if p.status_parcela == 'Pendente']
                                    if parcelas_pendentes:
                                        parcela_atual = parcelas_pendentes[0]
                                        msg_intro = f"Aqui está o código PIX Copia e Cola da sua parcela {parcela_atual.numero_parcela}:"
                                        send_message(phone_number, msg_intro)
                                        send_message(phone_number, parcela_atual.chave_pix_copia_cola)
                                        return jsonify({'status': 'ok'}), 200
                                
                                # Fallback se não encontrar a parcela
                                send_message(phone_number, "Não encontramos nenhuma parcela pendente associada a este número. Em caso de dúvidas, é só responder esta mensagem.")
                            # Outros botões de template: o defad não responde; a mensagem já fica
                            # registrada no Chatwoot pelo Hub para o atendente.
                        except Exception as e:
                            print(f"Erro no webhook ao redirecionar: {e}")
                else:
                    print("Webhook recebido, mas não contém 'messages'. Pode ser notificação de status de envio.")
                            
            return jsonify({'status': 'ok'}), 200
        return 'Not Found', 404
