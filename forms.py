from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField, DateField, TextAreaField, TimeField, SelectField, FloatField, MultipleFileField
from wtforms.validators import DataRequired, Email, Length, Optional, ValidationError
from flask_wtf.file import FileField, FileAllowed

class FormLogin(FlaskForm):
    email = StringField('E-mail', validators=[DataRequired(), Email()])
    senha = PasswordField('Senha', validators=[DataRequired(), Length(min=6)])
    botao_confirmar = SubmitField('Entrar')

class FormPaciente(FlaskForm):
    nome = StringField('Nome Completo', validators=[DataRequired(), Length(min=3, max=100)])
    cpf = StringField('CPF', validators=[DataRequired()])
    rg = StringField('RG', validators=[Optional()])
    nascimento = DateField('Data de Nascimento', validators=[DataRequired()], format='%Y-%m-%d')
    sexo = SelectField('Sexo', choices=[('Masculino', 'Masculino'), ('Feminino', 'Feminino'), ('Outro', 'Outro')])
    estado_civil = SelectField('Estado Civil', choices=[('Solteiro(a)', 'Solteiro(a)'), ('Casado(a)', 'Casado(a)'), ('Divorciado(a)', 'Divorciado(a)'), ('Viúvo(a)', 'Viúvo(a)')])
    profissao = StringField('Profissão', validators=[Optional()])
    celular = StringField('Celular/WhatsApp', validators=[DataRequired()])
    email = StringField('E-mail', validators=[DataRequired(message="Obrigatório cadastrar email"), Email()])
    cep = StringField('CEP', validators=[Optional()])
    endereco = StringField('Endereço', validators=[Optional()])
    numero = StringField('Número', validators=[Optional()])
    alergias = TextAreaField('Alergias', validators=[Optional()]) 
    observacoes = TextAreaField('Observações Internas', validators=[Optional()])
    submit = SubmitField('Cadastrar Paciente')

class FormAgenda(FlaskForm):
    data = DateField('Data', format='%Y-%m-%d', validators=[DataRequired()])
    hora = TimeField('Horário', format='%H:%M', validators=[DataRequired()])
    paciente_id = SelectField('Paciente', coerce=int, validators=[DataRequired()])
    botao_confirmar = SubmitField('Agendar')

class FormAtendimento(FlaskForm):
    queixa = TextAreaField('Queixa Principal', validators=[DataRequired()])
    exame_neuro = TextAreaField('Exame Físico/Neurológico')
    prescricao = TextAreaField('Prescrição Médica (Receituário)')
    pedidos_exames = TextAreaField('Pedidos de Exames Laboratoriais e Imagem')
    atestado_texto = TextAreaField('Observações Adicionais do Atestado')
    atestado_dias = StringField('Quantidade de dias de afastamento', default='0')
    cid = StringField('CID (Opcional)')
    retorno_meses = SelectField('Retorno em:', choices=[(0, 'Sem retorno'), (1, '1 mês'), (3, '3 meses'), (6, '6 meses'), (12, '1 ano')], coerce=int)
    arquivos_exames = MultipleFileField('Anexar Exames (Segure Ctrl para selecionar vários)')

    botao_confirmar = SubmitField('Salvar e Finalizar Atendimento')