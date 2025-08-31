import hashlib
import time
import requests
from flask import Flask, request, jsonify
import logging

# Configuração de logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- CONFIGURAÇÕES DO META ---
PIXEL_ID = '667399439720745'
ACCESS_TOKEN = 'EAAJYZABoJa7sBPTcx4jCWU6ZCOE8RU9Be2FHSXR07k1QgyFaRiwRetZBAlKAhl3nwCDPmINDgPpscHkEvulHQxsVp6KwyH2tIN4mmFyMhumYYWlLmmKyZBe6KjMVDzRJPZA2DOC5PcrEKgKGmplz1bSHuZARBVUWMH2qIMBZBmbsCO2LlBNAsZC2udaZA8At7OQZDZD'
META_API_URL = f'https://graph.facebook.com/v18.0/{PIXEL_ID}/events'

# Inicializa a aplicação Flask
app = Flask(__name__)

def hash_data(data):
    """Função para hashear os dados do usuário com SHA-256."""
    if data is None:
        return None
    return hashlib.sha256(str(data).lower().encode('utf-8')).hexdigest()

def prepare_user_data(payload):
    """Prepara o objeto user_data para a API do Meta, hasheando todas as informações."""
    user_data = {}
    
    try:
        # Extrai os dados do usuário do payload
        user = payload.get('data', {}).get('user', {})
        if not user:
            logger.error("Dados do usuário não encontrados no payload")
            return None
        
        # Extrai e hasheia os dados do usuário
        email = user.get('email')
        username = user.get('username')
        country = user.get('country')
        user_id = user.get('id')
        
        # Dados obrigatórios
        if not (email and user_id):
            logger.error("Email ou ID do usuário não encontrados")
            return None

        # Adiciona dados obrigatórios
        user_data['em'] = [hash_data(email)]
        user_data['external_id'] = [hash_data(str(user_id))]
        
        # Adiciona dados opcionais se disponíveis
        if username:
            parts = username.strip().split('_')
            if len(parts) > 0:
                user_data['fn'] = [hash_data(parts[0])]
                if len(parts) > 1:
                    user_data['ln'] = [hash_data(parts[1])]
        
        if country:
            user_data['country'] = [hash_data(country.lower())]
            
        # Adiciona client_user_agent como string (requisito do Facebook)
        user_data['client_user_agent'] = "GoxGain-Webhook/1.0"

        return user_data
        
    except Exception as e:
        logger.error(f"Erro ao preparar dados do usuário: {e}")
        return None

def send_conversion_event(event_name, user_data, custom_data=None):
    """Monta e envia um evento para a API de Conversões do Meta."""
    event_payload = {
        'data': [
            {
                'event_name': event_name,
                'event_time': int(time.time()),
                'action_source': 'website',
                'user_data': user_data,
            }
        ],
        'access_token': ACCESS_TOKEN
    }

    if custom_data:
        event_payload['data'][0]['custom_data'] = custom_data

    logger.info(f"Enviando evento '{event_name}' para a API do Meta...")
    response = requests.post(META_API_URL, json=event_payload)
    
    logger.info(f"Resposta da API do Meta: {response.status_code} - {response.text}")
    return response

@app.route('/webhook', methods=['POST'])
def meta_webhook():
    """Endpoint principal que recebe os dados da GOXGAIN."""
    payload = request.get_json()

    if not payload:
        logger.error("Requisição inválida, JSON esperado.")
        return jsonify({"error": "Requisição inválida, JSON esperado."}), 400

    # Verificar se event está presente
    event_type = payload.get('event')
    if not event_type:
        logger.error("O campo 'event' é obrigatório.")
        return jsonify({"error": "O campo 'event' é obrigatório."}), 400
    
    logger.info(f"Processando evento: {event_type}")

    # Prepara os dados do usuário (hasheados)
    user_data = prepare_user_data(payload)
    if not user_data:
        logger.error("Dados de usuário insuficientes para rastreamento.")
        return jsonify({"error": "Dados de usuário insuficientes para rastreamento."}), 400

    # Lógica para disparar eventos com base no event
    try:
        deposit_data = payload.get('data', {}).get('deposit', {})
        withdrawal_data = payload.get('data', {}).get('withdrawal', {})
        
        # Eventos de Depósito
        if event_type == 'DepositGenerated':
            if not deposit_data or 'amount' not in deposit_data:
                raise ValueError("Dados de depósito ausentes ou inválidos")
                
            amount = deposit_data.get('amount')
            custom_data = {
                'value': float(amount),
                'currency': 'BRL',
                'content_id': str(deposit_data.get('unique_id', '')),
                'status': deposit_data.get('status', 'pending')
            }
            send_conversion_event('InitiateCheckout', user_data, custom_data)
            
        elif event_type == 'DepositMade':
            if not deposit_data or 'amount' not in deposit_data:
                raise ValueError("Dados de depósito ausentes ou inválidos")
                
            amount = deposit_data.get('amount')
            is_first_deposit = deposit_data.get('first_deposit', False)
            custom_data = {
                'value': float(amount),
                'currency': 'BRL',
                'content_id': str(deposit_data.get('unique_id', '')),
                'status': 'completed'
            }
            
            # Envia Purchase para primeiro depósito
            if is_first_deposit:
                send_conversion_event('Purchase', user_data, custom_data)
                logger.info("Primeiro depósito detectado e processado")
            else:
                send_conversion_event('Purchase', user_data, custom_data)
                logger.info("Depósito recorrente detectado e processado")
        
        # Eventos de Usuário
        elif event_type == 'EmailConfirmed':
            confirmed_at = payload.get('data', {}).get('confirmed_at')
            custom_data = {'status': 'confirmed', 'confirmed_at': confirmed_at} if confirmed_at else None
            send_conversion_event('Lead', user_data, custom_data)
            
        elif event_type == 'UserRegistered':
            send_conversion_event('CompleteRegistration', user_data)
            # Também envia ViewContent para iniciar o funil
            send_conversion_event('ViewContent', user_data)
            
        elif event_type == 'BalanceZeroed':
            wallet_data = payload.get('data', {}).get('wallet', {})
            if not wallet_data:
                raise ValueError("Dados da carteira ausentes")
                
            custom_data = {
                'value': 0,
                'currency': wallet_data.get('currency', 'BRL'),
                'status': 'zeroed'
            }
            send_conversion_event('BalanceZero', user_data, custom_data)
            
        # Eventos de Saque
        elif event_type == 'user_withdrawal_requested':
            if not withdrawal_data or 'amount' not in withdrawal_data:
                raise ValueError("Dados de saque ausentes ou inválidos")
                
            amount = withdrawal_data.get('amount')
            custom_data = {
                'value': float(amount),
                'currency': 'BRL',
                'content_id': str(withdrawal_data.get('payment_id', '')),
                'status': withdrawal_data.get('status', 'pending')
            }
            send_conversion_event('WithdrawRequested', user_data, custom_data)
            
        elif event_type == 'user_withdrawal_completed':
            if not withdrawal_data or 'amount' not in withdrawal_data:
                raise ValueError("Dados de saque ausentes ou inválidos")
                
            amount = withdrawal_data.get('amount')
            custom_data = {
                'value': float(amount),
                'currency': 'BRL',
                'content_id': str(withdrawal_data.get('payment_id', '')),
                'status': withdrawal_data.get('status', 'approved')
            }
            send_conversion_event('WithdrawCompleted', user_data, custom_data)
            
        else:
            # Para outros eventos, apenas logamos mas não retornamos erro
            logger.info(f"Evento '{event_type}' recebido mas não processado (não requer ação).")
            return jsonify({"status": "success", "message": "Evento recebido mas não requer processamento."}), 200

        logger.info(f"Eventos para '{event_type}' processados com sucesso.")
        return jsonify({"status": "success", "message": f"Eventos para '{event_type}' processados."}), 200

    except Exception as e:
        logger.error(f"Erro ao processar o evento: {e}")
        return jsonify({"error": "Ocorreu um erro interno."}), 500

@app.route('/health', methods=['GET'])
def health_check():
    """Endpoint para verificar se o serviço está funcionando."""
    return jsonify({"status": "healthy", "service": "Meta Ads Tracking Webhook"}), 200

if __name__ == '__main__':
    app.run(debug=False, port=8080, host='0.0.0.0')
