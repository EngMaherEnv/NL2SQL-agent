from .database import SessionLocal, engine, Base
from .models import Branch, CarCategory, Car, Customer, Rental, Payment, CarMaintenance, QueryCache, ChatMessage, ChatSession
from datetime import datetime, date, timedelta
from sqlalchemy import text
import random

def init_db():
    # Always re-seed: drop all tables and recreate (picks up schema changes too)
    try:
        Base.metadata.drop_all(bind=engine)
        print("Dropped all tables.")
    except Exception as e:
        print(f"Drop skipped (tables may not exist yet): {e}")

    Base.metadata.create_all(bind=engine)
    print("Recreated all tables.")

    db = SessionLocal()

    # 1. Create Branches
    branches = [
        Branch(name="Downtown", location="123 Main St"),
        Branch(name="Airport", location="Terminal 1"),
        Branch(name="Northside", location="456 North Ave"),
    ]
    db.add_all(branches)
    db.commit()

    # 2. Create Categories
    categories = [
        CarCategory(name="Economy", base_rate_per_day=30.0),
        CarCategory(name="Sedan", base_rate_per_day=50.0),
        CarCategory(name="SUV", base_rate_per_day=80.0),
        CarCategory(name="Luxury", base_rate_per_day=150.0),
    ]
    db.add_all(categories)
    db.commit()

    # 3. Create Cars
    makes = ["Toyota", "Honda", "Ford", "BMW", "Mercedes", "Tesla"]
    colors = ["Red", "Blue", "Black", "White", "Silver"]
    cars = []
    
    # Reload to get IDs
    all_branches = db.query(Branch).all()
    all_categories = db.query(CarCategory).all()

    for i in range(50):
        category = random.choice(all_categories)
        make = random.choice(makes)
        model = "Model X" if make == "Tesla" else f"{make} Model {random.randint(1,5)}"
        
        car = Car(
            make=make,
            model=model,
            year=random.randint(2018, 2024),
            color=random.choice(colors),
            license_plate=f"ABC-{1000+i}",
            status="Available",
            branch_id=random.choice(all_branches).branch_id,
            category_id=category.category_id
        )
        cars.append(car)
    
    db.add_all(cars)
    db.commit()

    # 4. Create Customers
    customers = []
    for i in range(20):
        customer = Customer(
            first_name=f"User{i}",
            last_name=f"Lastname{i}",
            email=f"user{i}@example.com",
            phone=f"555-010{i}",
            driver_license=f"DL-{5000+i}",
            national_id=f"NID-{900000+i}"
        )
        customers.append(customer)
    db.add_all(customers)
    db.commit()

    # 5. Create Rentals & Payments (Past & Active)
    all_cars = db.query(Car).all()
    all_customers = db.query(Customer).all()
    
    for i in range(30):
        cust = random.choice(all_customers)
        car = random.choice(all_cars)
        
        # Past rental
        start_date = datetime.now() - timedelta(days=random.randint(10, 365))
        duration = random.randint(1, 14)
        end_date = start_date + timedelta(days=duration)
        
        # Calculate amount
        rate = next(c.base_rate_per_day for c in all_categories if c.category_id == car.category_id)
        total = rate * duration

        rental = Rental(
            rental_date=start_date,
            return_date=end_date,
            total_amount=total,
            status="Completed",
            customer_id=cust.customer_id,
            car_id=car.car_id
        )
        db.add(rental)
        db.flush() # get ID

        pay_method = random.choice(["Credit Card", "Cash"])
        payment = Payment(
            payment_date=end_date,
            amount=total,
            method=pay_method,
            card_number=f"**** **** **** {random.randint(1000,9999)}" if pay_method == "Credit Card" else None,
            card_expiry=f"{random.randint(1,12):02d}/{random.randint(25,29)}" if pay_method == "Credit Card" else None,
            rental_id=rental.rental_id
        )
        db.add(payment)

    # 6. Create some Active rentals (cars currently rented out)
    available_cars = [c for c in all_cars if c.status == "Available"]
    for i in range(10):
        if not available_cars:
            break
        cust = random.choice(all_customers)
        car = available_cars.pop(random.randint(0, len(available_cars) - 1))

        start_date = datetime.now() - timedelta(days=random.randint(1, 5))
        rate = next(c.base_rate_per_day for c in all_categories if c.category_id == car.category_id)

        rental = Rental(
            rental_date=start_date,
            return_date=None,
            total_amount=rate * 7,  # estimated 7-day rental
            status="Active",
            customer_id=cust.customer_id,
            car_id=car.car_id
        )
        db.add(rental)
        car.status = "Rented"

    # 7. Put a few cars in Maintenance
    available_cars = [c for c in all_cars if c.status == "Available"]
    for i in range(5):
        if not available_cars:
            break
        car = available_cars.pop(random.randint(0, len(available_cars) - 1))
        car.status = "Maintenance"

        maintenance = CarMaintenance(
            car_id=car.car_id,
            description=random.choice(["Oil change", "Tire rotation", "Brake inspection", "Engine tune-up", "Body repair"]),
            maintenance_date=date.today() - timedelta(days=random.randint(1, 3)),
            cost=round(random.uniform(50, 500), 2)
        )
        db.add(maintenance)

    db.commit()
    print("Database seeded successfully!")
    db.close()

if __name__ == "__main__":
    init_db()
