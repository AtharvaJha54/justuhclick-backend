import json
import random
import string
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from flask_mail import Mail, Message
import firebase_admin
from firebase_admin import credentials, auth, firestore
import requests
import os
from dotenv import load_dotenv
import socket


# --- App Initialization ---
app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY')

# --- NEW: Load all variables from .env file ---
load_dotenv()

# --- NEW: Read all secrets from os.environ ---
app.config['MAIL_SERVER'] = 'sandbox.smtp.mailtrap.io'  # from Mailtrap UI
app.config['MAIL_PORT'] = 2525                         # or port shown by Mailtrap
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USE_SSL'] = False
app.config['MAIL_USERNAME'] = os.environ.get('MAILTRAP_USERNAME')
app.config['MAIL_PASSWORD'] = os.environ.get('MAILTRAP_PASSWORD')
app.config['MAIL_DEFAULT_SENDER'] = 'no-reply@justuhclick.test'
mail = Mail(app)

# --- Firebase Initialization ---
cred = credentials.Certificate('firebase-service-account.json')
firebase_admin.initialize_app(cred)
db = firestore.client() 

# --- Razorpay Configuration ---
RAZORPAY_KEY_ID = os.environ.get('RAZORPAY_KEY_ID')
RAZORPAY_KEY_SECRET = os.environ.get('RAZORPAY_KEY_SECRET')
import razorpay
razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# --- Firebase Web API Key ---
FIREBASE_WEB_API_KEY = os.environ.get('FIREBASE_WEB_API_KEY')

# Initialize Mail
mail = Mail(app)

# --- DATABASE SIMULATION ---
OWNERS_DB = {
    'ayushkallingal@gmail.com': 'password123'
}
# --- HELPER FUNCTIONS ---

def get_product_by_id(hostel_id, product_doc_id):
    """Finds a product in Firestore by its hostel_id and Document ID."""
    try:
        doc_ref = db.collection('hostels').document(hostel_id).collection('products').document(product_doc_id)
        doc = doc_ref.get()
        if doc.exists:
            product_data = doc.to_dict()
            product_data['id'] = doc.id
            return product_data
        else:
            return None
    except Exception as e:
        print(f"Error getting product by ID: {e}")
        return None

def get_customer_by_id(customer_id):
    """Finds a customer in Firestore by their UID."""
    try:
        doc_ref = db.collection('customers').document(customer_id)
        doc = doc_ref.get()
        if doc.exists:
            return doc.to_dict()
        else:
            return None 
    except Exception as e:
        print(f"Error getting customer by ID: {e}")
        return None

def get_unique_categories(product_list):
    """Gets a list of unique categories from a list of products."""
    categories = set()
    for product in product_list:
        if 'category' in product: # Safety check
            categories.add(product['category'])
    return sorted(list(categories))

def generate_order_id():
    """Generates a random 6-character order ID."""
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))

def delete_firestore_collection(coll_ref, batch_size):
    """Recursively deletes a Firestore collection and all its subcollections."""
    try:
        docs = coll_ref.limit(batch_size).stream()
        deleted = 0
        for doc in docs:
            for sub_coll in doc.reference.collections():
                delete_firestore_collection(sub_coll, batch_size)
            doc.reference.delete()
            deleted += 1
        if deleted >= batch_size:
            return delete_firestore_collection(coll_ref, batch_size)
    except Exception as e:
        print(f"Error deleting collection: {e}")

# --- MAIN CUSTOMER ROUTES ---

# --- MAIN CUSTOMER ROUTES ---

@app.route('/')
def home():
    """Renders the main welcome page."""
    return render_template('index.html')

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    """Handles customer signup with Firebase Authentication."""
    if request.method == 'POST':
        phone = request.form['phone']
        password = request.form['password']
        name = request.form['name']
        email = request.form['email']
        
        # --- THIS IS THE FIX ---
        # We must format the phone number to E.164 format for Firebase
        firebase_phone = phone
        if not phone.startswith('+'):
            # A simple check: assumes an Indian number if no + is present
            if len(phone) == 10:
                firebase_phone = f"+91{phone}"
            else:
                # If it's not 10 digits, it's invalid anyway
                flash('Please enter a valid 10-digit phone number.', 'error')
                return redirect(url_for('signup'))
        # --- END FIX ---
        
        firebase_email = f"{phone}@justuhclick.com"

        try:
            # 1. Create the user in Firebase Authentication
            user_record = auth.create_user(
                email=firebase_email,
                password=password,
                phone_number=firebase_phone, # <-- Use the new formatted number
                display_name=name
            )
            uid = user_record.uid
            
            # 2. Save the rest of the data in Firestore
            customer_profile = {
                'name': name, 'email': email, 'phone': phone, # We save the original 10-digit number
                'room_number': '', 'current_hostel_id': ''
            }
            db.collection('customers').document(uid).set(customer_profile)
            
            session['customer_id'] = uid
            session['customer_name'] = name
            return redirect(url_for('select_hostel'))
        
        except auth.EmailAlreadyExistsError:
            flash('This phone number is already registered.', 'error')
            return redirect(url_for('signup'))
        except Exception as e:
            # This is where your error message came from
            flash(f'An error occurred: {e}', 'error')
            return redirect(url_for('signup'))
        
    return render_template('signup.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    """Handles customer login with Firebase Authentication."""
    if request.method == 'POST':
        phone = request.form['phone']
        password = request.form['password']
        firebase_email = f"{phone}@justuhclick.com"
        
        rest_api_url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FIREBASE_WEB_API_KEY}"
        payload = {"email": firebase_email, "password": password, "returnSecureToken": True}
        
        try:
            response = requests.post(rest_api_url, json=payload)
            data = response.json()
            
            if response.ok:
                uid = data['localId']
                
                customer_doc = db.collection('customers').document(uid).get()
                customer_name = customer_doc.to_dict().get('name', 'Customer')
                
                session['customer_id'] = uid
                session['customer_name'] = customer_name
                
                if 'customer_hostel_id' in session:
                    return redirect(url_for('product_catalogue'))
                return redirect(url_for('select_hostel'))
            else:
                flash('Invalid phone number or password.', 'error')
                return redirect(url_for('login'))
                
        except Exception as e:
            flash(f'An error occurred connecting to login services. {e}', 'error')
            return redirect(url_for('login'))
            
    return render_template('login.html')

@app.route('/select-hostel', methods=['GET', 'POST'])
def select_hostel():
    """Page for customers to select their hostel."""
    if 'customer_id' not in session:
        return redirect(url_for('login'))

    # Fetch all hostel documents from the 'hostels' collection
    hostels_ref = db.collection('hostels').stream()
    hostels_from_db = {}
    for hostel_doc in hostels_ref:
        hostels_from_db[hostel_doc.id] = hostel_doc.to_dict().get('name')

    if request.method == 'POST':
        hostel_id = request.form['hostel_id']
        if hostel_id in hostels_from_db:
            session['customer_hostel_id'] = hostel_id
            session['customer_hostel_name'] = hostels_from_db[hostel_id]
            session['cart'] = {}
            
            try:
                # Update the customer's profile in Firestore
                customer_ref = db.collection('customers').document(session['customer_id'])
                customer_ref.update({
                    'current_hostel_id': hostel_id
                })
            except Exception as e:
                print(f"Error updating customer profile: {e}")
            
            return redirect(url_for('product_catalogue'))
        else:
            flash('Please select a valid hostel.', 'error')

    return render_template('select_hostel.html', hostels=hostels_from_db)

@app.route('/products')
def product_catalogue():
    """Displays the product catalogue for the selected hostel."""
    if 'customer_id' not in session: return redirect(url_for('login'))
    if 'customer_hostel_id' not in session: return redirect(url_for('select_hostel'))

    hostel_id = session['customer_hostel_id']
    hostel_name = session['customer_hostel_name']
    
    products = []
    try:
        products_ref = db.collection('hostels').document(hostel_id).collection('products').stream()
        for doc in products_ref:
            product_data = doc.to_dict()
            product_data['id'] = doc.id 
            products.append(product_data)
    except Exception as e:
        print(f"Error fetching products: {e}")
        pass 

    categories = get_unique_categories(products)
    
    return render_template('product_catalogue.html', 
                           products=products, 
                           categories=categories, 
                           hostel_name=hostel_name)

# --- Service Email Helper ---
def send_service_email(admin_email, subject, customer, hostel_name, details_html):
    """Helper function to send a service request email."""
    try:
        if admin_email:
            msg = Message(subject,
                          sender=('JustUhClick Services', app.config['MAIL_DEFAULT_SENDER']),
                          recipients=[admin_email])
            
            email_body = f"""
            <html>
            <head>
                <style>
                    body {{ font-family: Arial, sans-serif; line-height: 1.6; }}
                    .container {{ width: 90%; margin: auto; padding: 20px; border: 1px solid #ddd; border-radius: 5px; }}
                    .header {{ font-size: 24px; color: #4F46E5; }}
                    .summary {{ margin-top: 20px; }}
                    .summary-item {{ margin-bottom: 10px; }}
                </style>
            </head>
            <body>
                <div class="container">
                    <h1 class="header">{subject}</h1>
                    <p>A new service has been requested for <strong>{hostel_name}</strong>.</p>
                    <div class="summary">
                        <div class="summary-item"><strong>Customer Name:</strong> {customer.get('name', 'N/A')}</div>
                        <div class="summary-item"><strong>Customer Phone:</strong> {session['customer_id']}</div>
                        <div class="summary-item"><strong>Customer Email:</strong> {customer.get('email', 'N/A')}</div>
                        <div class="summary-item"><strong>Room Number:</strong> {customer.get('room_number', 'Not Set')}</div>
                    </div>
                    <h2>Request Details</h2>
                    {details_html}
                </div>
            </body>
            </html>
            """
            msg.html = email_body
            try:
                mail.send(msg)
            except Exception as e:
                print(f"Non-fatal email error: {e}")
    except Exception as e:
        print(f"CRITICAL ERROR: Failed to send service email. {e}")
# --- CUSTOMER STATUS EMAIL HELPER ---
# --- CUSTOMER STATUS EMAIL HELPER ---
def send_customer_status_email(customer_email, customer_name, order_id, new_status):
    """Helper function to send an order status update to the customer."""
    try:
        if not customer_email:
            print(f"Skipping email: No email on file for customer in order {order_id}.")
            return

        subject = f"Your JustUhClick Order Status: {new_status} (ID: {order_id})"

        body_intro = ""
        if new_status == "Confirmed":
            body_intro = "Great news! Your order has been confirmed by the store."
        elif new_status == "Out for Delivery":
            body_intro = "Your order is on its way! It should arrive shortly."
        elif new_status == "Delivered":
            body_intro = "Your order has been delivered! We hope you enjoy it."
        elif new_status == "Canceled":
            body_intro = f"We're sorry, but your order for {order_id} has been canceled."
        else:
            body_intro = f"Your order status has been updated to: {new_status}."

        msg = Message(
            subject,
            sender=("JustUhClick", app.config['MAIL_DEFAULT_SENDER']),
            recipients=[customer_email]
        )

        msg.html = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; max-width: 600px; margin: auto; padding: 20px; border: 1px solid #ddd; border-radius: 5px; }}
                h1 {{ color: #4F46E5; }} p {{ line-height: 1.6; }}
            </style>
        </head>
        <body>
            <h1>Hi {customer_name},</h1>
            <p>{body_intro}</p>
            <p><strong>Order ID:</strong> {order_id}</p>
            <p><strong>New Status:</strong> {new_status}</p>
            <br>
            <p>Thanks for shopping with JustUhClick!</p>
        </body>
        </html>
        """

        try:
            mail.send(msg)
        except Exception as e:
            print(f"Non-fatal email error: {e}")

    except Exception as e:
        print(f"CRITICAL ERROR: Failed to send customer status email. {e}")

# --- Service Booking Routes ---
@app.route('/services')
def services_hub():
    """Displays the main services hub page."""
    if 'customer_id' not in session:
        flash('Please log in to book a service.', 'info')
        return redirect(url_for('login'))
    if 'customer_hostel_id' not in session:
        flash('Please select your hostel before booking a service.', 'info')
        return redirect(url_for('select_hostel'))
    return render_template('services.html')

@app.route('/book/printing', methods=['GET', 'POST'])
def book_printing():
    """Displays the page for booking a printing service."""
    if 'customer_id' not in session: return redirect(url_for('login'))
    if 'customer_hostel_id' not in session: return redirect(url_for('select_hostel'))
    
    if request.method == 'POST':
        page_count = request.form.get('page_count')
        print_type = request.form.get('print_type')
        copies = request.form.get('copies')
        print_style = request.form.get('print_style')
        total_price = request.form.get('total_price')
        notes = request.form.get('notes')
        
        customer = get_customer_by_id(session['customer_id'])
        if customer is None: customer = {} # Safety check
        hostel_id = session['customer_hostel_id']
        hostel_name = session.get('customer_hostel_name', '')
        
        service_id = generate_order_id() 
        new_request = {
            'id': service_id, 'service_type': 'Printing', 'customer_id': session['customer_id'],
            'hostel_id': hostel_id, 'status': 'Pending', 'price': total_price,
            'details': f"Pages: {page_count}, Copies: {copies}, Type: {print_type}, Style: {print_style}, Notes: {notes}",
        }
        db.collection('service_requests').document(service_id).set(new_request) # Save to Firestore
        
        admin_email = next((doc.id for doc in db.collection('admins').where('hostel_id', '==', hostel_id).limit(1).stream()), None)
        subject = f"New Service Request: Printing (ID: {service_id})"
        details_html = f"<p><strong>Service:</strong> Printing</p><p><strong>Est. Price:</strong> ₹{total_price}</p><p><strong>Pages:</strong> {page_count}</p><p><strong>Copies:</strong> {copies}</p><p><strong>Type:</strong> {print_type}</p><p><strong>Style:</strong> {print_style}</p><p><strong>Notes:</strong> {notes}</p>"
        send_service_email(admin_email, subject, customer, hostel_name, details_html)
        
        flash('Your print job has been submitted!', 'success')
        return redirect(url_for('services_hub'))
    return render_template('book_printing.html')

@app.route('/book/ironing', methods=['GET', 'POST'])
def book_ironing():
    """Displays the page for booking an ironing service."""
    if 'customer_id' not in session: return redirect(url_for('login'))
    if 'customer_hostel_id' not in session: return redirect(url_for('select_hostel'))
    
    if request.method == 'POST':
        est_weight = request.form.get('est_weight')
        pickup_time = request.form.get('pickup_time')
        delivery_speed = request.form.get('delivery_speed')
        notes = request.form.get('notes')
        
        customer = get_customer_by_id(session['customer_id'])
        if customer is None: customer = {} # Safety check
        hostel_id = session['customer_hostel_id']
        hostel_name = session.get('customer_hostel_name', '')
        
        service_id = generate_order_id()
        new_request = {
            'id': service_id, 'service_type': 'Ironing', 'customer_id': session['customer_id'],
            'hostel_id': hostel_id, 'status': 'Pending', 'est_weight': est_weight,
            'actual_weight': 0, 'price': 0,
            'details': f"Pickup: {pickup_time}, Speed: {delivery_speed}, Notes: {notes}"
        }
        db.collection('service_requests').document(service_id).set(new_request) # Save to Firestore
        
        admin_email = next((doc.id for doc in db.collection('admins').where('hostel_id', '==', hostel_id).limit(1).stream()), None)
        subject = f"New Service Request: Ironing (ID: {service_id})"
        details_html = f"<p><strong>Service:</strong> Ironing</p><p><strong>Est. Weight:</strong> {est_weight}</p><p><strong>Pickup:</strong> {pickup_time}</p><p><strong>Speed:</strong> {delivery_speed}</p><p><strong>Notes:</strong> {notes}</p>"
        send_service_email(admin_email, subject, customer, hostel_name, details_html)
        
        flash('Your request for ironing has been submitted!', 'success')
        return redirect(url_for('services_hub'))
    return render_template('book_ironing.html')

@app.route('/book/laundry', methods=['GET', 'POST'])
def book_laundry():
    """Displays the page for booking a laundry service."""
    if 'customer_id' not in session: return redirect(url_for('login'))
    if 'customer_hostel_id' not in session: return redirect(url_for('select_hostel'))
    
    if request.method == 'POST':
        est_weight = request.form.get('est_weight')
        pickup_time = request.form.get('pickup_time')
        delivery_speed = request.form.get('delivery_speed')
        notes = request.form.get('notes')
        
        customer = get_customer_by_id(session['customer_id'])
        if customer is None: customer = {} # Safety check
        hostel_id = session['customer_hostel_id']
        hostel_name = session.get('customer_hostel_name', '')
        
        service_id = generate_order_id()
        new_request = {
            'id': service_id, 'service_type': 'Laundry', 'customer_id': session['customer_id'],
            'hostel_id': hostel_id, 'status': 'Pending', 'est_weight': est_weight,
            'actual_weight': 0, 'price': 0,
            'details': f"Pickup: {pickup_time}, Speed: {delivery_speed}, Notes: {notes}"
        }
        db.collection('service_requests').document(service_id).set(new_request) # Save to Firestore
        
        admin_email = next((doc.id for doc in db.collection('admins').where('hostel_id', '==', hostel_id).limit(1).stream()), None)
        subject = f"New Service Request: Laundry (ID: {service_id})"
        details_html = f"<p><strong>Service:</strong> Laundry</p><p><strong>Est. Weight:</strong> {est_weight}</p><p><strong>Pickup:</strong> {pickup_time}</p><p><strong>Speed:</strong> {delivery_speed}</p><p><strong>Notes:</strong> {notes}</p>"
        send_service_email(admin_email, subject, customer, hostel_name, details_html)
        
        flash('Your request for laundry has been submitted!', 'success')
        return redirect(url_for('services_hub'))
    return render_template('book_laundry.html')

@app.route('/checkout', methods=['GET', 'POST'])
def checkout():
    """Displays the final payment page OR handles the final order placement."""
    if 'customer_id' not in session:
        return redirect(url_for('login'))
    if 'cart' not in session or not session['cart']:
        return redirect(url_for('product_catalogue'))

    hostel_id = session['customer_hostel_id']
    hostel_name = session.get('customer_hostel_name', 'Your Hostel')
    cart = session.get('cart', {})
    cart_items = []
    total_price = 0

    try:
        for product_id_str, quantity in cart.items():
            product = get_product_by_id(hostel_id, product_id_str)
            if not product:
                session['cart'].pop(product_id_str, None)
                flash(f"An item in your cart is no longer available and was removed.", 'error')
                return redirect(url_for('view_cart'))
            if product['stock'] < quantity:
                flash(f"Sorry, {product['name']} went out of stock. Your cart has been updated.", 'error')
                return redirect(url_for('view_cart'))
            total = product['price'] * quantity
            total_price += total
            cart_items.append({
                'id': product['id'], 'name': product['name'], 'price': product['price'],
                'quantity': quantity, 'total': total, 'image': product['image']
            })
    except Exception as e:
        print(f"Error building checkout cart: {e}")
        flash("An error occurred loading your cart. Please try again.", "error")
        return redirect(url_for('product_catalogue'))

    if request.method == 'POST':
        room_number = request.form.get('room_number', 'N/A')
        payment_method = request.form.get('payment_method')
        razorpay_payment_id = request.form.get('razorpay_payment_id') 
        
        try:
            customer_ref = db.collection('customers').document(session['customer_id'])
            customer_ref.update({'room_number': room_number})
        except Exception as e:
            print(f"Error saving room number: {e}")
        
        new_order_id = generate_order_id()
        new_order = {
            'id': new_order_id, 'customer_id': session['customer_id'], 'hostel_id': hostel_id,
            'items': cart_items, 'total_price': total_price, 'status': 'Placed', 
            'room_number': room_number, 'payment_method': payment_method,
            'payment_id': razorpay_payment_id 
        }
        
        try:
            db.collection('orders').document(new_order_id).set(new_order)
        except Exception as e:
            print(f"CRITICAL ERROR: Failed to save order! {e}")
            flash("CRITICAL ERROR: Your order could not be saved! Please contact support.", "error")
            return redirect(url_for('checkout'))
        
        session.pop('cart', None)
        
        try:
            admin_email = next((doc.id for doc in db.collection('admins').where('hostel_id', '==', hostel_id).limit(1).stream()), None)
            customer = get_customer_by_id(session['customer_id'])
            if customer is None: customer = {'name': 'Unknown Customer', 'email': 'N/A'}
            
            if admin_email and customer:
                subject = f"New Order Received! ID: {new_order_id}"
                email_body = f"""
                <html>
                <head>
                    <style>
                        body {{ font-family: Arial, sans-serif; line-height: 1.6; }}
                        .container {{ width: 90%; margin: auto; padding: 20px; border: 1px solid #ddd; border-radius: 5px; }}
                        .header {{ font-size: 24px; color: #4F46E5; }} .summary {{ margin-top: 20px; }}
                        .summary-item {{ margin-bottom: 10px; }} .total {{ font-size: 20px; font-weight: bold; margin-top: 20px; }}
                        table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
                        th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
                        th {{ background-color: #f4f4f4; }}
                    </style>
                </head>
                <body>
                    <div class="container">
                        <h1 class="header">New Order: {new_order_id}</h1>
                        <p>A new order has been placed for <strong>{hostel_name}</strong>.</p>
                        <div class="summary">
                            <div class="summary-item"><strong>Customer Name:</strong> {customer.get('name', 'N/A')}</div>
                            <div class="summary-item"><strong>Customer Phone:</strong> {customer.get('phone', 'N/A')}</div>
                            <div class="summary-item"><strong>Customer Email:</strong> {customer.get('email', 'N/A')}</div>
                            <div class="summary-item"><strong>Room Number:</strong> {room_number}</div>
                            <div class="summary-item"><strong>Payment Method:</strong> {payment_method}</div>
                        </div>
                        <h2>Order Summary</h2>
                        <table>
                            <thead><tr><th>Item</th><th>Quantity</th><th>Price</th></tr></thead>
                            <tbody>
                """
                for item in cart_items:
                    email_body += f"<tr><td>{item['name']}</td><td>{item['quantity']}</td><td>₹{item['total']}</td></tr>"
                email_body += f"""
                            </tbody>
                        </table>
                        <div class="total">Total Price: ₹{total_price}</div>
                    </div>
                </body>
                </html>
                """
                msg = Message(subject,
                              sender=('JustUhClick Orders', app.config['MAIL_DEFAULT_SENDER']),
                              recipients=[admin_email])
                msg.html = email_body
                try:
                    mail.send(msg)
                except Exception as e:
                    print(f"Non-fatal email error: {e}")
        except Exception as e:
            print(f"CRITICAL ERROR: Failed to send order email. {e}")
        
        return redirect(url_for('order_confirmation', order_id=new_order_id))

    return render_template('payment.html', 
                           cart_items=cart_items, 
                           total_price=total_price, 
                           hostel_name=hostel_name)


@app.route('/order/<order_id>')
def order_confirmation(order_id):
    """Displays the order confirmation/tracking page."""
    if 'customer_id' not in session:
        return redirect(url_for('login'))
        
    order = db.collection('orders').document(order_id).get()
    
    if not order.exists or order.to_dict().get('customer_id') != session['customer_id']:
        flash('Order not found.', 'error')
        return redirect(url_for('product_catalogue'))
        
    return render_template('order_confirmation.html', order=order.to_dict())

# --- THIS IS THE NEW FUNCTION ---
@app.route('/create-payment-order', methods=['POST'])
def create_payment_order():
    """Creates a Razorpay order on the server."""
    if 'customer_id' not in session or 'cart' not in session or not session['cart']:
        return jsonify({'error': 'Invalid session or empty cart'}), 400

    hostel_id = session['customer_hostel_id']
    cart = session.get('cart', {})
    total_price = 0

    for product_id_str, quantity in cart.items():
        product = get_product_by_id(hostel_id, product_id_str)
        if product:
            total_price += product['price'] * quantity

    if total_price == 0:
        return jsonify({'error': 'Cannot pay for an empty cart'}), 400

    order_amount = total_price * 100 
    order_currency = 'INR'
    order_receipt = f'order_rcptid_{generate_order_id()}'

    try:
        response = razorpay_client.order.create({
            'amount': order_amount,
            'currency': order_currency,
            'receipt': order_receipt
        })
        return jsonify({
            'order_id': response['id'], 'amount': response['amount'],
            'currency': response['currency'], 'key': RAZORPAY_KEY_ID
        })
    except Exception as e:
        print(f"Error creating Razorpay order: {e}")
        return jsonify({'error': 'Payment server error'}), 500

# --- CART API ROUTES (FOR JAVASCRIPT) ---

@app.route('/update-cart', methods=['POST'])
def update_cart():
    """Handles adding, updating, and removing items from the cart."""
    if 'customer_id' not in session: return jsonify({'error': 'Not logged in'}), 401
    hostel_id = session.get('customer_hostel_id')
    if not hostel_id: return jsonify({'error': 'Hostel not selected'}), 400

    cart = session.get('cart', {})
    is_js_request = request.is_json
    
    if is_js_request:
        data = request.json
        product_id = data.get('product_id'); change = data.get('change')
    else:
        product_id = request.form.get('product_id'); change = int(request.form.get('change', 0))

    if not product_id:
        if is_js_request: return jsonify({'error': 'Missing product ID'}), 400
        else: flash('An error occurred.', 'error'); return redirect(url_for('view_cart'))

    product_id_str = str(product_id)
    
    try:
        # --- THIS IS THE NEW, CORRECT LOGIC ---
        
        # 1. Define the reference to the product document
        product_ref = db.collection('hostels').document(hostel_id).collection('products').document(product_id_str)
        
        # 2. Create the transaction object
        transaction = db.transaction()
        
        # 3. Call our new transactional helper function
        # We pass it the transaction, the product reference, and all the variables it needs
        new_quantity, new_stock = transactional_update_stock(
            transaction, 
            product_ref, 
            change, 
            cart, 
            product_id_str
        )
        # --- END NEW LOGIC ---

        # 4. Update the session cart (after the transaction is successful)
        if new_quantity > 0:
            cart[product_id_str] = new_quantity
        else:
            if product_id_str in cart:
                del cart[product_id_str]
        
        session['cart'] = cart

        # 5. Send success response
        if is_js_request:
            return jsonify({
                'success': True, 'new_quantity': new_quantity,
                'total_items': sum(cart.values()), 'new_stock': new_stock
            })
        else:
            return redirect(url_for('view_cart'))

    except Exception as e:
        # This catches errors, including "Not enough stock!"
        error_message = str(e)
        if "Not enough stock!" in error_message:
            if is_js_request: return jsonify({'success': False, 'error': 'Not enough stock!'}), 400
            else: flash('Sorry, not enough stock for that item.', 'error'); return redirect(url_for('view_cart'))
        
        print(f"Error in update_cart: {e}") # Print the full error for debugging
        if is_js_request: return jsonify({'success': False, 'error': error_message}), 500
        else: flash(f'An error occurred: {error_message}', 'error'); return redirect(url_for('view_cart'))
@app.route('/cart')
def view_cart():
    """Displays the shopping cart page."""
    if 'customer_id' not in session: return redirect(url_for('login'))
    hostel_id = session.get('customer_hostel_id')
    if not hostel_id: return redirect(url_for('select_hostel'))

    cart = session.get('cart', {}); cart_items = []; total_price = 0
    if cart:
        for product_id_str, quantity in cart.items():
            product = get_product_by_id(hostel_id, product_id_str)
            if product:
                total = product['price'] * quantity; total_price += total
                cart_items.append({
                    'id': product['id'], 'name': product['name'], 'price': product['price'],
                    'quantity': quantity, 'total': total, 'image': product['image']
                })
    return render_template('cart.html', cart_items=cart_items, total_price=total_price)
# --- OWNER (SUPER ADMIN) ROUTES ---

def delete_firestore_collection(coll_ref, batch_size):
    """
    Recursively deletes a Firestore collection and all its subcollections.
    """
    try:
        docs = coll_ref.limit(batch_size).stream()
        deleted = 0

        for doc in docs:
            # Recursively delete subcollections
            for sub_coll in doc.reference.collections():
                delete_firestore_collection(sub_coll, batch_size)
            
            # Delete the document itself
            doc.reference.delete()
            deleted += 1

        if deleted >= batch_size:
            # Continue deleting in batches
            return delete_firestore_collection(coll_ref, batch_size)
    except Exception as e:
        print(f"Error deleting collection: {e}")

@app.route('/owner/login', methods=['GET', 'POST'])
def owner_login():
    """Handles login for the site Owner."""
    if 'owner_logged_in' in session: return redirect(url_for('owner_dashboard'))
    if request.method == 'POST':
        email = request.form['email']; password = request.form['password']
        if email in OWNERS_DB and OWNERS_DB[email] == password:
            session['owner_logged_in'] = True; session['owner_email'] = email
            return redirect(url_for('owner_dashboard'))
        else:
            flash('Invalid owner credentials.', 'error')
    return render_template('owner_login.html')

@app.route('/owner/dashboard')
def owner_dashboard():
    """Displays the main owner dashboard (protected)."""
    if 'owner_logged_in' not in session:
        return redirect(url_for('owner_login'))
    
    hostels_ref = db.collection('hostels').stream()
    hostels_from_db = {}
    for hostel_doc in hostels_ref:
        hostels_from_db[hostel_doc.id] = hostel_doc.to_dict().get('name')
    
    return render_template('owner_main_dashboard.html', hostels_db=hostels_from_db)

@app.route('/owner/logout')
def owner_logout():
    """Logs out the owner."""
    session.pop('owner_logged_in', None); session.pop('owner_email', None)
    return redirect(url_for('owner_login'))


# --- NEW OWNER ACTION ROUTES ---

@app.route('/owner/add_hostel', methods=['POST'])
def owner_add_hostel():
    """Handles the 'Add Hostel' form submission."""
    if 'owner_logged_in' not in session:
        return redirect(url_for('owner_login'))
        
    hostel_id = request.form['hostel_id'].upper()
    hostel_name = request.form['hostel_name']
    admin_email = request.form['admin_email']
    admin_password = request.form['admin_password']

    if not all([hostel_id, hostel_name, admin_email, admin_password]):
        flash('All fields are required.', 'error')
        return redirect(url_for('owner_dashboard'))

    try:
        hostel_ref = db.collection('hostels').document(hostel_id)
        if hostel_ref.get().exists:
            flash('That Hostel ID already exists.', 'error')
            return redirect(url_for('owner_dashboard'))
            
        admin_ref = db.collection('admins').document(admin_email)
        if admin_ref.get().exists:
            flash('That Admin Email already exists.', 'error')
            return redirect(url_for('owner_dashboard'))

        hostel_data = {'name': hostel_name, 'location': 'Not Set'}
        db.collection('hostels').document(hostel_id).set(hostel_data)
        
        admin_data = {
            'password': admin_password, 'hostel_id': hostel_id, 'name': f'Admin ({hostel_id})',
            'contact_number': '', 'upi_id': ''
        }
        db.collection('admins').document(admin_email).set(admin_data)
        
        flash(f'Hostel "{hostel_name}" and admin "{admin_email}" created successfully!', 'success')
    except Exception as e:
        print(f"Error adding hostel: {e}")
        flash('An error occurred.', 'error')
    
    return redirect(url_for('owner_dashboard'))


@app.route('/owner/edit_hostel', methods=['POST'])
def owner_edit_hostel():
    """Handles the 'Edit Hostel' modal submission."""
    if 'owner_logged_in' not in session:
        return redirect(url_for('owner_login'))
        
    hostel_id = request.form['hostel_id']
    new_name = request.form['hostel_name']

    try:
        hostel_ref = db.collection('hostels').document(hostel_id)
        hostel_ref.update({'name': new_name})
        flash(f'Hostel "{hostel_id}" updated successfully.', 'success')
    except Exception as e:
        print(f"Error editing hostel: {e}")
        flash('Hostel not found or an error occurred.', 'error')
        
    return redirect(url_for('owner_dashboard'))


@app.route('/owner/delete_hostel', methods=['POST'])
def owner_delete_hostel():
    """Handles the 'Delete Hostel' button submission."""
    if 'owner_logged_in' not in session:
        return redirect(url_for('owner_login'))
        
    hostel_id = request.form['hostel_id']

    try:
        hostel_ref = db.collection('hostels').document(hostel_id)
        if not hostel_ref.get().exists:
            flash('Hostel not found.', 'error')
            return redirect(url_for('owner_dashboard'))
        
        products_subcollection = hostel_ref.collection('products')
        delete_firestore_collection(products_subcollection, 10)
        hostel_ref.delete()
            
        admin_to_delete_ref = None
        admins_query = db.collection('admins').where('hostel_id', '==', hostel_id).limit(1).stream()
        for doc in admins_query:
            admin_to_delete_ref = doc.reference
            break
        if admin_to_delete_ref:
            admin_to_delete_ref.delete()
            
        orders_query = db.collection('orders').where('hostel_id', '==', hostel_id).stream()
        for doc in orders_query: doc.reference.delete()
            
        services_query = db.collection('service_requests').where('hostel_id', '==', hostel_id).stream()
        for doc in services_query: doc.reference.delete()

        flash(f'Hostel "{hostel_id}" and all associated data deleted.', 'success')
    except Exception as e:
        print(f"Error deleting hostel: {e}")
        flash('An error occurred during deletion.', 'error')
        
    return redirect(url_for('owner_dashboard'))

# --- ADMIN (HOSTEL) ROUTES ---

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    """Handles login for Hostel Admins."""
    if 'admin_logged_in' in session:
        return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':
        hostel_id = request.form['hostel_id']
        password = request.form['password']
        
        admin = None
        admin_email = None 

        try:
            admins_ref = db.collection('admins').where('hostel_id', '==', hostel_id).limit(1).stream()
            for doc in admins_ref:
                admin_data = doc.to_dict()
                if admin_data.get('password') == password:
                    admin = admin_data
                    admin_email = doc.id
                    break
        except Exception as e:
            print(f"Error querying admin login: {e}")
            flash('An error occurred during login. Please try again.', 'error')
            return render_template('admin_login.html')
        
        if admin:
            session['admin_logged_in'] = True
            session['admin_hostel_id'] = admin['hostel_id']
            session['admin_name'] = admin['name']
            session['admin_email'] = admin_email 
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid Hostel ID or password.', 'error')
            
    return render_template('admin_login.html')

@app.route('/admin/dashboard')
def admin_dashboard():
    """Displays the main admin dashboard (protected)."""
    # First check: Are they logged in at all?
    if 'admin_logged_in' not in session:
        return redirect(url_for('admin_login'))
    
    # Second check: Is their session valid (does it have the email)?
    admin_email = session.get('admin_email')
    if not admin_email: 
        # --- THIS IS THE FIX ---
        # The session is broken. Log them out completely to break the loop.
        flash('Your session was invalid. Please log in again.', 'error')
        session.pop('admin_logged_in', None)
        session.pop('admin_hostel_id', None)
        session.pop('admin_name', None)
        session.pop('admin_email', None) 
        return redirect(url_for('admin_login'))
        # --- END FIX ---

    # If we get here, the session is valid.
    admin_details = db.collection('admins').document(admin_email).get().to_dict()
    if not admin_details:
        flash('Admin account not found.', 'error')
        return redirect(url_for('admin_login'))
        
    hostel_id = session['admin_hostel_id']
    hostel_name_doc = db.collection('hostels').document(hostel_id).get()
    hostel_name = hostel_name_doc.to_dict().get('name', 'Unknown Hostel')
    
    # Fetch products
    products = []
    products_ref = db.collection('hostels').document(hostel_id).collection('products').stream()
    for doc in products_ref:
        product_data = doc.to_dict()
        product_data['id'] = doc.id
        products.append(product_data)
    
    # Fetch orders
    admin_orders = []
    orders_ref = db.collection('orders').where('hostel_id', '==', hostel_id).stream()
    for doc in orders_ref:
        order = doc.to_dict()
        customer = get_customer_by_id(order['customer_id'])
        order['customer_name'] = customer.get('name', 'N/A') if customer else 'N/A'
        order['customer_phone'] = order['customer_id']
        admin_orders.append(order)
    admin_orders.reverse() 
    
    # Fetch Customers
    admin_customers = []
    cust_ref = db.collection('customers').where('current_hostel_id', '==', hostel_id).stream()
    for doc in cust_ref:
        details = doc.to_dict()
        admin_customers.append({
            'phone': doc.id,
            'name': details.get('name', 'N/A')
        })
            
    # Fetch Service Requests
    admin_service_requests = []
    req_ref = db.collection('service_requests').where('hostel_id', '==', hostel_id).stream()
    for doc in req_ref:
        req = doc.to_dict()
        customer = get_customer_by_id(req['customer_id'])
        req['customer_name'] = customer.get('name', 'N/A') if customer else 'N/A'
        req['customer_phone'] = req['customer_id']
        admin_service_requests.append(req)
    admin_service_requests.reverse()
    
    return render_template('admin_dashboard.html', 
                           hostel_name=hostel_name, 
                           orders=admin_orders,
                           products=products, 
                           customers=admin_customers,
                           service_requests=admin_service_requests,
                           admin_email=admin_email,
                           admin_contact_number=admin_details.get('contact_number', ''),
                           admin_upi_id=admin_details.get('upi_id', ''))

@app.route('/admin/manage_order', methods=['POST'])
def admin_manage_order():
    """Handles order status updates and deletions by the admin."""
    if 'admin_logged_in' not in session:
        return redirect(url_for('admin_login'))

    order_id = request.form.get('order_id')
    action = request.form.get('action')
    
    order_ref = db.collection('orders').document(order_id)
    order = order_ref.get().to_dict()

    if not order or order['hostel_id'] != session['admin_hostel_id']:
        flash('Invalid order or permission denied.', 'error')
        return redirect(url_for('admin_dashboard'))
    
    if action == 'update_status':
        new_status = request.form.get('new_status')
        order_ref.update({'status': new_status})
        
        try:
            customer_id = order.get('customer_id')
            customer = get_customer_by_id(customer_id)
            if customer:
                customer_email = customer.get('email')
                customer_name = customer.get('name', 'Customer')
                send_customer_status_email(customer_email, customer_name, order_id, new_status)
                flash(f"Order {order_id} status updated. Customer notified.", 'success')
            else:
                flash(f"Order {order_id} status updated. (Could not find customer to email.)", 'info')
        except Exception as e:
            print(f"Error during customer email step: {e}")
            flash(f"Order {order_id} status updated, but failed to send email.", 'error')
        
    elif action == 'delete':
        order_ref.delete()
        flash(f'Order {order_id} has been deleted.', 'success')

    return redirect(url_for('admin_dashboard'))

@app.route('/admin/update_profile', methods=['POST'])
def admin_update_profile():
    """Handles admin profile detail updates."""
    if 'admin_logged_in' not in session or 'admin_email' not in session:
        return redirect(url_for('admin_login'))
    
    admin_email = session['admin_email']
    admin_name = request.form.get('admin_name')
    admin_contact = request.form.get('admin_contact')
    
    try:
        admin_ref = db.collection('admins').document(admin_email)
        admin_ref.update({
            'name': admin_name,
            'contact_number': admin_contact
        })
        session['admin_name'] = admin_name
        flash('Profile updated successfully!', 'success')
    except Exception as e:
        flash('Error updating profile.', 'error')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/change_password', methods=['POST'])
def admin_change_password():
    """Handles admin password change."""
    if 'admin_logged_in' not in session or 'admin_email' not in session:
        return redirect(url_for('admin_login'))

    admin_email = session['admin_email']
    current_password = request.form.get('current_password')
    new_password = request.form.get('new_password')
    confirm_password = request.form.get('confirm_password')

    admin = db.collection('admins').document(admin_email).get().to_dict()

    if not admin or admin['password'] != current_password:
        flash('Your current password was incorrect.', 'error')
        return redirect(url_for('admin_dashboard'))
    if new_password != confirm_password:
        flash('New passwords do not match.', 'error')
        return redirect(url_for('admin_dashboard'))
        
    db.collection('admins').document(admin_email).update({'password': new_password})
    flash('Password changed successfully!', 'success')
    return redirect(url_for('admin_dashboard'))
@app.route('/admin/add_product', methods=['POST'])
def admin_add_product():
    """Handles the 'Add Item' form submission."""
    if 'admin_logged_in' not in session:
        return redirect(url_for('admin_login'))
    
    hostel_id = session['admin_hostel_id']
    
    try:
        name = request.form['product_name']
        price = int(request.form['product_price'])
        stock = int(request.form['product_stock'])
        category = request.form['product_category']
        image_url = request.form.get('product_image_url', 'https://placehold.co/300x200/cccccc/333?text=No+Image')
        if not image_url:
            image_url = 'https://placehold.co/300x200/cccccc/333?text=No+Image'

        new_product = {
            'name': name, 'price': price, 'stock': stock,
            'category': category, 'image': image_url
        }
        
        # Firestore will auto-generate an ID when we .add()
        db.collection('hostels').document(hostel_id).collection('products').add(new_product)
        
        flash(f'Product "{name}" added successfully!', 'success')
    except Exception as e:
        print(f"Error adding product: {e}")
        flash(f'Error adding product: Please check all fields.', 'error')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/manage_product', methods=['POST'])
def admin_manage_product():
    """Handles editing and deleting products."""
    if 'admin_logged_in' not in session:
        return redirect(url_for('admin_login'))

    hostel_id = session['admin_hostel_id']
    action = request.form.get('action')
    product_id = request.form.get('product_id')
    
    product_ref = db.collection('hostels').document(hostel_id).collection('products').document(product_id)
    product_to_manage = product_ref.get().to_dict()

    if not product_to_manage:
        flash('Product not found.', 'error')
        return redirect(url_for('admin_dashboard'))

    if action == 'edit':
        try:
            updates = {
                'name': request.form['product_name'],
                'price': int(request.form['product_price']),
                'stock': int(request.form['product_stock']),
                'category': request.form['product_category'],
                'image': request.form.get('product_image_url', 'https://placehold.co/300x200/cccccc/333?text=No+Image') or 'https://placehold.co/300x200/cccccc/333?text=No+Image'
            }
            product_ref.update(updates)
            flash(f"Product updated successfully!", 'success')
        except Exception as e:
            flash(f'Error updating product: Please check all fields.', 'error')
            
    elif action == 'delete':
        product_ref.delete()
        flash(f"Product deleted.", 'success')
    
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/manage_service', methods=['POST'])
def admin_manage_service():
    """Handles service request status updates (e.g., Complete, Delete)."""
    if 'admin_logged_in' not in session:
        return redirect(url_for('admin_login'))

    request_id = request.form.get('request_id')
    action = request.form.get('action')
    
    service_ref = db.collection('service_requests').document(request_id)
    service_request = service_ref.get().to_dict()

    # Security checks
    if not service_request:
        flash('Service request not found.', 'error')
        return redirect(url_for('admin_dashboard'))
        
    if service_request['hostel_id'] != session['admin_hostel_id']:
        flash('Invalid request or permission denied.', 'error')
        return redirect(url_for('admin_dashboard'))
    
    # Perform the action
    if action == 'complete':
        service_ref.update({'status': 'Completed'})
        flash(f'Service request {request_id} marked as complete.', 'success')
        
    elif action == 'delete':
        service_ref.delete()
        flash(f'Service request {request_id} deleted.', 'success')

    return redirect(url_for('admin_dashboard'))


@app.route('/admin/set_service_price', methods=['POST'])
def admin_set_service_price():
    """Admin sets the final weight and price for a service."""
    if 'admin_logged_in' not in session:
        return redirect(url_for('admin_login'))
    
    request_id = request.form.get('request_id')
    actual_weight = request.form.get('actual_weight')
    price = request.form.get('price')
    
    # Find the service request in Firestore
    service_ref = db.collection('service_requests').document(request_id)
    service_request = service_ref.get().to_dict()

    # Security check: ensure this admin owns this request
    if not service_request or service_request['hostel_id'] != session['admin_hostel_id']:
        flash('Invalid request or permission denied.', 'error')
        return redirect(url_for('admin_dashboard'))
    
    # Update the document in Firestore
    service_ref.update({
        'actual_weight': actual_weight,
        'price': price,
        'status': 'AwaitingConfirmation' # This is the new status
    })
    
    flash(f'Price sent to customer for request {request_id}.', 'success')
    # (We will email the customer about this in a later step)
    
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/update_payment_id', methods=['POST'])
def admin_update_payment_id():
    """Handles admin updating their UPI ID."""
    if 'admin_logged_in' not in session or 'admin_email' not in session:
        return redirect(url_for('admin_login'))
    
    admin_email = session['admin_email']
    new_upi_id = request.form.get('upi_id')
    
    # --- THIS IS THE NEW FIREBASE LOGIC ---
    try:
        admin_ref = db.collection('admins').document(admin_email)
        admin_ref.update({'upi_id': new_upi_id})
        flash('Payment ID updated successfully!', 'success')
    except Exception as e:
        flash('Error updating payment ID.', 'error')
        
    return redirect(url_for('admin_dashboard'))
# --- END OF NEW FUNCTION ---

@app.route('/admin/logout')
def admin_logout():
    """Logs out the admin."""
    session.pop('admin_logged_in', None)
    session.pop('admin_hostel_id', None)
    session.pop('admin_name', None)
    session.pop('admin_email', None) 
    return redirect(url_for('admin_login'))

# --- CUSTOMER LOGOUT ---

@app.route('/logout')
def logout():
    """Logs out the customer."""
    session.pop('customer_id', None)
    session.pop('customer_name', None)
    session.pop('customer_hostel_id', None)
    session.pop('customer_hostel_name', None)
    session.pop('cart', None)
    return redirect(url_for('home'))

@app.route('/profile')
def customer_profile():
    """Displays the customer's profile, orders, and settings."""
    if 'customer_id' not in session:
        return redirect(url_for('login'))
        
    customer_id = session['customer_id']
    customer = get_customer_by_id(customer_id)
    if not customer:
        # This can happen if the user's session is valid
        # but their customer document was deleted.
        return redirect(url_for('logout'))
    
    # --- THIS IS THE FIX ---
    # The line "customer['phone'] = customer_id" has been DELETED.
    # The 'customer' dictionary *already* contains the correct
    # 10-digit phone number from the Firestore document.
    # --- END FIX ---
    
    all_customer_orders = []
    # Query for orders
    orders_ref = db.collection('orders').where('customer_id', '==', customer_id).stream()
    for order in orders_ref:
        all_customer_orders.append(order.to_dict())
    all_customer_orders.reverse() # Show newest first
    
    # Separate orders
    active_orders = [o for o in all_customer_orders if o['status'] in ['Placed', 'Confirmed', 'Out for Delivery']]
    past_orders = [o for o in all_customer_orders if o['status'] in ['Delivered', 'Canceled']]
    
    # Query for service requests
    all_service_requests = []
    req_ref = db.collection('service_requests').where('customer_id', '==', customer_id).stream()
    for req in req_ref:
        all_service_requests.append(req.to_dict())
    all_service_requests.reverse()
    
    # Separate service requests
    active_services = [s for s in all_service_requests if s['status'] in ['Pending', 'AwaitingConfirmation', 'Confirmed']]
    past_services = [s for s in all_service_requests if s['status'] not in ['Pending', 'AwaitingConfirmation', 'Confirmed']]
    
    return render_template('customer_profile.html', 
                           customer=customer, 
                           active_orders=active_orders, 
                           past_orders=past_orders,
                           active_services=active_services, 
                           past_services=past_services)


@app.route('/profile/update', methods=['POST'])
def customer_update_profile():
    """Handles updates to the customer's profile (name, room number)."""
    if 'customer_id' not in session:
        return redirect(url_for('login'))
    customer_id = session['customer_id']
    
    try:
        new_name = request.form.get('name')
        new_room_number = request.form.get('room_number')
        
        db.collection('customers').document(customer_id).update({
            'name': new_name, 'room_number': new_room_number
        })
        session['customer_name'] = new_name
        flash('Profile updated successfully!', 'success')
    except Exception as e:
        flash('There was an error updating your profile.', 'error')
    return redirect(url_for('customer_profile'))

@app.route('/profile/confirm_service', methods=['POST'])
def customer_confirm_service():
    """Customer confirms or declines the price for a service."""
    if 'customer_id' not in session:
        return redirect(url_for('login'))
    
    request_id = request.form.get('request_id')
    action = request.form.get('action')
    
    # Get the service request from Firestore
    service_ref = db.collection('service_requests').document(request_id)
    service_request = service_ref.get().to_dict()

    # Security check: ensure this request belongs to this customer
    if not service_request or service_request['customer_id'] != session['customer_id']:
        flash('Invalid service request.', 'error')
        return redirect(url_for('customer_profile'))
            
    if action == 'confirm':
        # Update status to Confirmed
        service_ref.update({'status': 'Confirmed'})
        flash('Service confirmed! The admin will now proceed.', 'success')
        
        # --- SEND CONFIRMATION EMAIL TO ADMIN ---
        try:
            hostel_id = service_request['hostel_id']
            hostel_doc = db.collection('hostels').document(hostel_id).get()
            hostel_name = hostel_doc.to_dict().get('name', '')
            customer = get_customer_by_id(session['customer_id'])
            # Find the admin's email
            admin_email = next((doc.id for doc in db.collection('admins').where('hostel_id', '==', hostel_id).limit(1).stream()), None)
            
            subject = f"Service Request CONFIRMED! (ID: {request_id})"
            details_html = f"""
                <p>The customer has <strong>CONFIRMED</strong> the price for service request {request_id}.</p>
                <p><strong>Service:</strong> {service_request['service_type']}</p>
                <p><strong>Actual Weight:</strong> {service_request.get('actual_weight', 'N/A')}</p>
                <p><strong>Final Price:</strong> ₹{service_request.get('price', 'N/A')}</p>
                <p>You can now proceed with the service.</p>
            """
            send_service_email(admin_email, subject, customer, hostel_name, details_html)
        except Exception as e:
            print(f"CRITICAL ERROR: Failed to send service confirmation email. {e}")
            
    elif action == 'decline':
        # Update status to Canceled
        service_ref.update({'status': 'Canceled'})
        flash('Service request has been canceled.', 'success')
        # (We could also email the admin here, but it's less critical)

    return redirect(url_for('customer_profile'))

@firestore.transactional
def transactional_update_stock(transaction, product_ref, change, cart, product_id_str):
    """
    This is the new, correct transactional function.
    It runs in a "safe mode" to prevent race conditions.
    """
    snapshot = product_ref.get(transaction=transaction)
    if not snapshot.exists:
        raise Exception("Product not found")
        
    product_data = snapshot.to_dict()
    current_stock = product_data.get('stock', 0)
    
    current_quantity_in_cart = cart.get(product_id_str, 0)
    new_quantity_in_cart = current_quantity_in_cart + change
    
    stock_change = 0
    if new_quantity_in_cart > current_quantity_in_cart:
        stock_change = change
        if current_stock < stock_change:
            raise Exception("Not enough stock!")
    elif new_quantity_in_cart < current_quantity_in_cart:
        stock_change = change

    new_stock = current_stock - stock_change
    
    # This update happens *inside* the transaction, which is correct
    transaction.update(product_ref, {'stock': new_stock})
    
    return new_quantity_in_cart, new_stock

# ============================
# MOBILE API ROUTES
# ============================

from flask import jsonify

@app.route("/api/services", methods=["GET"])
def api_get_services():
    services = [
        {"name": "Laundry Service", "price": "50"},
        {"name": "Printing Service", "price": "5 per page"},
        {"name": "Ironing Service", "price": "10 per cloth"}
    ]
    return jsonify(services)


# --- RUN THE APP ---

if __name__ == '__main__':
    app.run(debug=True)