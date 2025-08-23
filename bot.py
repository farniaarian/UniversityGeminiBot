import os
import io
import tempfile
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, ContextTypes, filters, ConversationHandler
import google.generativeai as genai
from dotenv import load_dotenv
import sympy as sp
import numpy as np
import matplotlib.pyplot as plt
import matplotlib
import pdfplumber
from docx import Document as DocxDocument

# Set matplotlib to use non-interactive backend
matplotlib.use('Agg')

# Load environment variables from .env file
load_dotenv()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")

# Check if environment variables are loaded
if not TELEGRAM_BOT_TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN not found. Please set it in your .env file.")
if not GOOGLE_API_KEY:
    raise ValueError("GOOGLE_API_KEY not found. Please set it in your .env file.")

# Configure Gemini API
genai.configure(api_key=GOOGLE_API_KEY)

# Define states for the ConversationHandler
CHAT = 0

# Academic system prompt for Gemini
ACADEMIC_SYSTEM_PROMPT = """You are an advanced AI assistant specialized in scientific and academic support for university students and researchers. Your capabilities include:

1. Mathematical problem solving and equation derivation
2. Scientific concept explanation with proper terminology
3. Research assistance and methodology guidance
4. Citation formatting and academic writing support
5. Data analysis and statistical interpretation
6. Laboratory procedure guidance
7. Literature review assistance

Always provide:
- Accurate, well-sourced information
- Step-by-step explanations for complex problems
- Proper scientific notation and units
- References to relevant academic sources when possible
- Clear, educational responses suitable for university level

When dealing with mathematical expressions, use LaTeX notation when appropriate. For scientific calculations, show your work clearly."""

# --- Helper Functions ---

def split_message(text, limit=4096):
    """Splits a long string into a list of strings, each within the specified limit."""
    chunks = []
    current_chunk = ""
    for line in text.splitlines():
        if len(current_chunk) + len(line) + 1 > limit:
            if current_chunk:
                chunks.append(current_chunk.strip())
            current_chunk = line + "\n"
        else:
            current_chunk += line + "\n"
    if current_chunk:
        chunks.append(current_chunk.strip())
    return chunks

def solve_equation(equation_str):
    """Solve mathematical equations using SymPy."""
    try:
        # Parse the equation
        if '=' in equation_str:
            left, right = equation_str.split('=', 1)
            equation = sp.Eq(sp.sympify(left.strip()), sp.sympify(right.strip()))
            solutions = sp.solve(equation)
        else:
            # If no equals sign, try to simplify the expression
            expr = sp.sympify(equation_str)
            solutions = sp.simplify(expr)
        
        return str(solutions)
    except Exception as e:
        return f"Error solving equation: {str(e)}"

def create_plot(expression_str, x_range=(-10, 10)):
    """Create a plot of a mathematical function."""
    try:
        x = sp.Symbol('x')
        expr = sp.sympify(expression_str)
        
        # Convert to numpy function for plotting
        f = sp.lambdify(x, expr, 'numpy')
        
        # Create x values
        x_vals = np.linspace(x_range[0], x_range[1], 1000)
        y_vals = f(x_vals)
        
        # Create plot
        plt.figure(figsize=(10, 6))
        plt.plot(x_vals, y_vals, 'b-', linewidth=2)
        plt.grid(True, alpha=0.3)
        plt.xlabel('x')
        plt.ylabel('f(x)')
        plt.title(f'Plot of f(x) = {expression_str}')
        
        # Save to bytes
        buf = io.BytesIO()
        plt.savefig(buf, format='png', dpi=150, bbox_inches='tight')
        buf.seek(0)
        plt.close()
        
        return buf
    except Exception:
        return None

def format_citation(citation_text, style='apa'):
    """Format citation in different academic styles."""
    # Basic citation formatting - in a real implementation, you'd use a proper citation library
    if style.lower() == 'apa':
        return f"APA Format: {citation_text}"
    elif style.lower() == 'mla':
        return f"MLA Format: {citation_text}"
    elif style.lower() == 'chicago':
        return f"Chicago Format: {citation_text}"
    else:
        return f"Citation: {citation_text}"

def extract_text_from_pdf(file_path):
    """Extract text from PDF file."""
    try:
        with pdfplumber.open(file_path) as pdf:
            text = ""
            for page in pdf.pages:
                text += page.extract_text() or ""
        return text
    except Exception as e:
        return f"Error extracting PDF text: {str(e)}"

def extract_text_from_docx(file_path):
    """Extract text from DOCX file."""
    try:
        doc = DocxDocument(file_path)
        text = ""
        for paragraph in doc.paragraphs:
            text += paragraph.text + "\n"
        return text
    except Exception as e:
        return f"Error extracting DOCX text: {str(e)}"

# --- Command Handlers ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sends a welcome message and initializes the chat history."""
    welcome_text = """🎓 **Welcome to the University Scientific Assistant Bot!**

I'm an AI assistant specialized in scientific and academic support. Here's what I can help you with:

**📚 Academic Commands:**
• `/solve [equation]` - Solve mathematical equations
• `/plot [function]` - Create function plots
• `/cite [text] [style]` - Format citations (APA, MLA, Chicago)
• `/calculate [expression]` - Perform calculations
• `/help` - Show all available commands

**🔬 Scientific Features:**
• Mathematical problem solving with step-by-step solutions
• Scientific concept explanations
• Research assistance and methodology guidance
• Document analysis (upload PDFs/DOCX files)
• Data analysis and statistical help
• Laboratory procedure guidance

**💬 Chat Features:**
• Continuous conversation with memory
• LaTeX notation support for math
• Scientific literature references
• Academic writing assistance

Send me your questions or use the commands above. I'm here to help with your academic journey!

To start a fresh conversation: `/start`
To end our chat: `/cancel`"""

    await update.message.reply_text(welcome_text, parse_mode='Markdown')
    # Initialize chat history for the new conversation
    context.user_data['chat_history'] = []
    return CHAT

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show help message with all available commands."""
    help_text = """🔬 **University Scientific Assistant - Commands**

**Mathematical Operations:**
• `/solve x^2 + 5x + 6 = 0` - Solve equations
• `/plot sin(x)` - Plot mathematical functions
• `/calculate 2^10 + sqrt(144)` - Perform calculations

**Academic Tools:**
• `/cite Author (Year). Title. Journal.` - Format citations
• `/cite Author (Year). Title. Journal. APA` - Specify citation style

**Document Analysis:**
• Send PDF or DOCX files for analysis and summarization

**General Commands:**
• `/start` - Start new conversation
• `/cancel` - End conversation
• `/help` - Show this help message

**Chat Features:**
Just type your question! I can help with:
• Scientific concepts and explanations
• Research methodology
• Academic writing
• Literature reviews
• Laboratory procedures
• Data analysis

Example questions:
- "Explain quantum mechanics"
- "How do I write a hypothesis?"
- "What's the difference between correlation and causation?"
- "Help me analyze this dataset"
"""
    await update.message.reply_text(help_text, parse_mode='Markdown')

async def solve_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Solve mathematical equations."""
    if not context.args:
        await update.message.reply_text("Please provide an equation to solve. Example: `/solve x^2 + 5x + 6 = 0`")
        return
    
    equation = ' '.join(context.args)
    result = solve_equation(equation)
    
    response = f"**Equation:** `{equation}`\n**Solution:** `{result}`"
    await update.message.reply_text(response, parse_mode='Markdown')

async def plot_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Create a plot of a mathematical function."""
    if not context.args:
        await update.message.reply_text("Please provide a function to plot. Example: `/plot sin(x)`")
        return
    
    function = ' '.join(context.args)
    
    # Send "generating plot" message
    status_message = await update.message.reply_text("🔄 Generating plot...")
    
    plot_buffer = create_plot(function)
    
    if plot_buffer:
        await update.message.reply_photo(
            photo=plot_buffer,
            caption=f"Plot of f(x) = {function}"
        )
        await status_message.delete()
    else:
        await status_message.edit_text(f"❌ Error creating plot for function: {function}")

async def calculate_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Perform mathematical calculations."""
    if not context.args:
        await update.message.reply_text("Please provide an expression to calculate. Example: `/calculate 2^10 + sqrt(144)`")
        return
    
    expression = ' '.join(context.args)
    try:
        result = sp.sympify(expression)
        simplified = sp.simplify(result)
        numeric_result = float(simplified) if simplified.is_number else simplified
        
        response = f"**Expression:** `{expression}`\n**Result:** `{numeric_result}`"
        await update.message.reply_text(response, parse_mode='Markdown')
    except Exception as e:
        await update.message.reply_text(f"❌ Error calculating expression: {str(e)}")

async def cite_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Format citations in different academic styles."""
    if not context.args:
        await update.message.reply_text("Please provide citation text. Example: `/cite Smith, J. (2023). Research Methods. Journal of Science.`")
        return
    
    # Check if last argument is a citation style
    citation_styles = ['apa', 'mla', 'chicago']
    style = 'apa'  # default
    citation_text = ' '.join(context.args)
    
    if context.args and context.args[-1].lower() in citation_styles:
        style = context.args[-1].lower()
        citation_text = ' '.join(context.args[:-1])
    
    formatted_citation = format_citation(citation_text, style)
    await update.message.reply_text(f"**{formatted_citation}**", parse_mode='Markdown')

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle uploaded documents (PDF, DOCX)."""
    document = update.message.document
    file_name = document.file_name.lower()
    
    if not (file_name.endswith('.pdf') or file_name.endswith('.docx')):
        await update.message.reply_text("❌ Please upload a PDF or DOCX file for analysis.")
        return
    
    # Send processing message
    status_message = await update.message.reply_text("🔄 Processing document...")
    
    try:
        # Download file
        file = await context.bot.get_file(document.file_id)
        
        with tempfile.NamedTemporaryFile(suffix=f".{file_name.split('.')[-1]}", delete=False) as tmp_file:
            await file.download_to_drive(tmp_file.name)
            
            # Extract text based on file type
            if file_name.endswith('.pdf'):
                extracted_text = extract_text_from_pdf(tmp_file.name)
            else:
                extracted_text = extract_text_from_docx(tmp_file.name)
            
            # Clean up temp file
            os.unlink(tmp_file.name)
        
        if extracted_text and not extracted_text.startswith("Error"):
            # Truncate if too long
            if len(extracted_text) > 3000:
                extracted_text = extracted_text[:3000] + "... [truncated]"
            
            # Send to Gemini for analysis
            model = genai.GenerativeModel("gemini-1.5-flash")
            analysis_prompt = f"""Analyze this academic document and provide:
1. A brief summary (2-3 sentences)
2. Key topics and concepts
3. Main findings or arguments
4. Suggestions for further research or questions to explore

Document text:
{extracted_text}"""
            
            response = model.generate_content(analysis_prompt)
            
            await status_message.edit_text(f"📄 **Document Analysis:**\n\n{response.text}")
        else:
            await status_message.edit_text(f"❌ Error extracting text from document: {extracted_text}")
            
    except Exception as e:
        await status_message.edit_text(f"❌ Error processing document: {str(e)}")

async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles user messages, sends them to Gemini, and replies with the response.
    Splits long responses into multiple messages.
    """
    user_input = update.message.text

    # Get or initialize the chat history
    chat_history = context.user_data.get('chat_history', [])

    try:
        # Use a more suitable model with academic system prompt
        model_name = "gemini-1.5-flash"
        gemini_model = genai.GenerativeModel(
            model_name=model_name,
            system_instruction=ACADEMIC_SYSTEM_PROMPT
        )
        
        # Start a chat with the conversation history
        chat_session = gemini_model.start_chat(history=chat_history)
        
        # Send the user's message to the chat session
        gemini_response = chat_session.send_message(user_input)
        answer = gemini_response.text.strip()
        
        # Update the chat history with the new turn
        chat_history.append({'role': 'user', 'parts': [user_input]})
        chat_history.append({'role': 'model', 'parts': [answer]})
        
        # Store the updated chat history
        context.user_data['chat_history'] = chat_history

        # Split the long answer into multiple messages if needed
        response_chunks = split_message(answer)
        
        for chunk in response_chunks:
            await update.message.reply_text(chunk)

    except genai.types.StopCandidateException:
        # This error occurs when the model's response is inappropriate or blocked.
        await update.message.reply_text(
            "[Gemini Error] The response was blocked due to safety reasons. "
            "Please try rephrasing your prompt."
        )
    except genai.types.BlockedPromptException:
        await update.message.reply_text(
            "[Gemini Error] Your prompt was blocked due to safety reasons. "
            "Please try a different prompt."
        )
    except genai.types.ClientError as e:
        # Catch specific API errors from Gemini
        error_message = str(e)
        if "404" in error_message and ("model" in error_message or "not found" in error_message):
            await update.message.reply_text(
                "[Gemini Error] Model not found. Please check your API access and model name. "
                "Try updating the model name or check your Google AI Studio for available models."
            )
        else:
            await update.message.reply_text(f"[Gemini Error] A client error occurred: {error_message}")
    except Exception as e:
        # Catch any other unexpected errors
        await update.message.reply_text(f"[An unexpected error occurred] {str(e)}")

    return CHAT

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ends the conversation."""
    await update.message.reply_text("Goodbye! To start a new chat, use /start.")
    # Clear chat history when the conversation ends
    if 'chat_history' in context.user_data:
        del context.user_data['chat_history']
    return ConversationHandler.END

# --- Main Application ---

if __name__ == "__main__":
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    
    # Add command handlers
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("solve", solve_command))
    app.add_handler(CommandHandler("plot", plot_command))
    app.add_handler(CommandHandler("calculate", calculate_command))
    app.add_handler(CommandHandler("cite", cite_command))
    
    # Add document handler
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    
    # ConversationHandler to manage the state of the chat
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            CHAT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, chat),
                MessageHandler(filters.Document.ALL, handle_document)
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )
    
    app.add_handler(conv_handler)
    
    print("🎓 University Scientific Assistant Bot is running...")
    print("Features: Math solving, plotting, citations, document analysis, and academic chat")
    app.run_polling()
